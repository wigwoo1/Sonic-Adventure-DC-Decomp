/* Compare real emulated execution under reproducible host render schedules. */
#include "host_vmu_clock.h"

#include <evmu/hw/evmu_address_space.h>
#include <evmu/hw/evmu_clock.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_sfr.h>
#include <inttypes.h>
#include <stdio.h>

#ifdef HOST_VMU_EXACT_TIMING
#include "host_vmu_cpu_timing.h"
#endif

enum { START = 0x400, LOW = 0x20, HIGH = 0x21, SECOND_NS = 1000000000 };
static const uint64_t origin = UINT64_C(500000000000);
static const uint64_t duration = UINT64_C(2000000000);
static const uint8_t counter_program[] = {
    EVMU_OPCODE_INC, LOW,
    EVMU_OPCODE_LD, LOW,
    EVMU_OPCODE_BNZ, 2,
    EVMU_OPCODE_INC, HIGH,
    EVMU_OPCODE_BR, (uint8_t)-10
};

struct measurement {
    uint64_t cycle_ns;
    uint64_t quanta;
    uint64_t pending_ns;
    uint64_t debt_ns;
    unsigned count;
    unsigned pc;
};

static int initialize_device(EvmuDevice *device, uint8_t oscillator)
{
    size_t bytes = sizeof counter_program;
    if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(device->pFlash, START, counter_program, &bytes)) ||
        bytes != sizeof counter_program ||
        !GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) ||
        !GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, EVMU_ADDRESS_SFR_OCR, oscillator)) ||
        !GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, EVMU_ADDRESS_SFR_IE, 0)))
        return 0;
    EvmuCpu_setPc(device->pCpu, START);
    return 1;
}

static int sample(EvmuDevice *device, struct host_vmu_clock *clock, uint64_t elapsed)
{
    const uint64_t previous = clock->completed_quanta;
    return host_vmu_clock_advance(clock, device, origin + elapsed) == HOST_VMU_CLOCK_OK &&
           clock->completed_quanta - previous <= HOST_VMU_MAX_QUANTA;
}

static int run_schedule(unsigned fps, uint8_t oscillator, struct measurement *out)
{
    /* Each timestamp is absolute. Integer rounding never accumulates.
     * The irregular schedule includes a 120 ms stall and a duplicate read. */
    static const uint32_t intervals[] = {120000000, 3000000, 17000000, 0, 41000000, 5000000};
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    if (!device)
        return 0;
    struct host_vmu_clock clock;
    host_vmu_clock_start(&clock, origin);
    int success = 0;
    if (!initialize_device(device, oscillator))
        goto done;

    uint64_t elapsed = 0;
    for (unsigned frame = 1; elapsed < duration; ++frame) {
        uint64_t next = fps ? (uint64_t)frame * SECOND_NS / fps :
            elapsed + intervals[(frame - 1) % (sizeof intervals / sizeof *intervals)];
        elapsed = next < duration ? next : duration;
        if (!sample(device, &clock, elapsed))
            goto done;
    }
    while (clock.pending_ns >= HOST_VMU_QUANTUM_NS)
        if (!sample(device, &clock, elapsed))
            goto done;

    /* No advancement at an identical or reversed timestamp. */
    uint64_t quanta = clock.completed_quanta;
    if (!sample(device, &clock, elapsed) ||
        host_vmu_clock_advance(&clock, device, origin + elapsed - 1) != HOST_VMU_CLOCK_REVERSED ||
        clock.completed_quanta != quanta || clock.last_ns != origin + elapsed)
        goto done;

    *out = (struct measurement){
        .cycle_ns = EvmuClock_systemTicksPerCycle(device->pClock),
        .quanta = quanta,
        .pending_ns = clock.pending_ns,
        .debt_ns = clock.instruction_debt_ns,
        .count = EvmuRam_readData(device->pRam, LOW) | (EvmuRam_readData(device->pRam, HIGH) << 8),
        .pc = EvmuCpu_pc(device->pCpu),
    };
    success = 1;

done:
    GBL_UNREF(device);
    return success;
}

static int check_backlog(void)
{
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    if (!device)
        return 0;
    struct host_vmu_clock clock;
    host_vmu_clock_start(&clock, origin);
    const uint64_t stall = 120000000;
    const uint64_t remainder = HOST_VMU_QUANTUM_NS - 1;
    const int success = initialize_device(device, 0) &&
        sample(device, &clock, stall + remainder) &&
        clock.completed_quanta == HOST_VMU_MAX_QUANTA &&
        clock.pending_ns == stall + remainder - HOST_VMU_MAX_QUANTA * (uint64_t)HOST_VMU_QUANTUM_NS &&
        sample(device, &clock, stall + remainder) &&
        clock.completed_quanta == stall / HOST_VMU_QUANTUM_NS && clock.pending_ns == remainder &&
        sample(device, &clock, stall + remainder + 1) && clock.pending_ns == 0 &&
        clock.completed_quanta == stall / HOST_VMU_QUANTUM_NS + 1;
    GBL_UNREF(device);
    return success;
}

static uint64_t observed_cycles(struct measurement result)
{
    unsigned count = result.count;
    unsigned offset = result.pc - START;
    if (!offset)
        return UINT64_C(6) * count + count / 256;
    /* The high byte has yet to advance at these points in a rollover. */
    if (offset <= 6 && count % 256 == 0)
        count += 256;
    if (!count)
        return 0;
    const uint64_t complete = UINT64_C(6) * (count - 1) + (count - 1) / 256;
    switch (offset) {
    case 2: return complete + 1;
    case 4: return complete + 2;
    case 6: return complete + 4;
    case 8: return complete + 4 + (count % 256 == 0);
    default: return 0;
    }
}

static int compare_schedules(uint8_t oscillator)
{
    struct measurement baseline = {0};
    const unsigned rates[] = {60, 120, 240, 0};
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) {
        struct measurement current;
        if (!run_schedule(rates[i], oscillator, &current))
            return 0;
        printf("clock osc=%u fps=%u quanta=%" PRIu64 " pending_ns=%" PRIu64 " cycle_ns=%" PRIu64 " count=%u pc=%u debt_ns=%" PRIu64 "\n",
               (unsigned)oscillator, rates[i], current.quanta, current.pending_ns,
               current.cycle_ns, current.count, current.pc, current.debt_ns);
        if (i == 0)
            baseline = current;
        if (current.quanta != duration / HOST_VMU_QUANTUM_NS || current.pending_ns != 0 ||
            current.count != baseline.count || current.cycle_ns != baseline.cycle_ns ||
            current.pc != baseline.pc || current.cycle_ns == 0 || current.debt_ns != baseline.debt_ns)
            return 0;
    }

    /* The core completes whole instructions. Allow at most two cycles of
     * excess per update. The final program counter resolves partial iterations. */
    const uint64_t target_cycles = duration / baseline.cycle_ns;
    const uint64_t measured_cycles = observed_cycles(baseline);
    if (!baseline.count || measured_cycles < target_cycles ||
        measured_cycles > target_cycles + 2 * baseline.quanta)
        return 0;
#ifdef HOST_VMU_EXACT_TIMING
    if (baseline.debt_ns >= 2 * baseline.cycle_ns ||
        measured_cycles * baseline.cycle_ns != duration + baseline.debt_ns)
        return 0;
#endif
    printf("clock osc=%u expected_cycles=%" PRIu64 " observed_cycles=%" PRIu64 "\n",
           (unsigned)oscillator, target_cycles, measured_cycles);
    return 1;
}

#ifdef HOST_VMU_EXACT_TIMING
static int verify_oscillator_change(void)
{
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    if (!device)
        return 0;
    EvmuTicks debt_ns = 0;
    const int passed = initialize_device(device, EVMU_SFR_OCR_OCR5_MASK) &&
        GBL_RESULT_SUCCESS(host_vmu_cpu_advance_exact(device->pCpu, 1, &debt_ns)) &&
        debt_ns == EVMU_CLOCK_OSC_QUARTZ_TCYC_1_12 - 1 && EvmuCpu_pc(device->pCpu) == START + 2 &&
        GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, EVMU_ADDRESS_SFR_OCR, 0)) &&
        GBL_RESULT_SUCCESS(host_vmu_cpu_advance_exact(device->pCpu, debt_ns, &debt_ns)) &&
        debt_ns == 0 && EvmuCpu_pc(device->pCpu) == START + 2 &&
        GBL_RESULT_SUCCESS(host_vmu_cpu_advance_exact(device->pCpu, 0, &debt_ns)) &&
        debt_ns == 0 && EvmuCpu_pc(device->pCpu) == START + 2 &&
        GBL_RESULT_SUCCESS(host_vmu_cpu_advance_exact(device->pCpu, 1, &debt_ns)) &&
        debt_ns == EVMU_CLOCK_OSC_RC_TCYC_1_12 - 1 && EvmuCpu_pc(device->pCpu) == START + 4;
    GBL_UNREF(device);
    return passed;
}
#endif

int main(void)
{
    if (!compare_schedules(0) || !compare_schedules(EVMU_SFR_OCR_OCR5_MASK) || !check_backlog())
        return 1;
#ifdef HOST_VMU_EXACT_TIMING
    if (!verify_oscillator_change())
        return 1;
    puts("VMU clock carried debt across an oscillator change and a zero-time update.");
#endif
    puts("VMU clock passed four host schedules at two oscillator settings, bounded catch-up, and clock edge checks.");
    return 0;
}
