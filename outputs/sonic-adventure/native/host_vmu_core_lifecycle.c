/* Linux diagnostic for repeated creation and release of a VMU device. */
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_device.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_ram.h>
#include <malloc.h>
#include <stdint.h>
#include <stdio.h>

static int run_session(void)
{
    static const uint8_t program[] = {EVMU_OPCODE_INC, 0x20, EVMU_OPCODE_NOP};
    const EvmuPc origin = 0x0400;
    size_t length = sizeof program;
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    if (!device) return 0;
    int passed = 0;
    if (!GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) ||
        !GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(device->pFlash, origin, program, &length)) ||
        length != sizeof program ||
        !GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, 0x20, 42))) goto done;
    EvmuCpu_setPc(device->pCpu, origin);
    for (unsigned step = 0; step < 2; ++step)
        if (!GBL_RESULT_SUCCESS(EvmuCpu_runNext(device->pCpu))) goto done;
    passed = EvmuCpu_pc(device->pCpu) == origin + sizeof program &&
             EvmuRam_readData(device->pRam, 0x20) == 43;
done:
    GBL_UNREF(device);
    return passed;
}

static void sample_heap(unsigned sessions)
{
    const struct mallinfo2 memory = mallinfo2();
    printf("heap: sessions=%u arena_in_use=%zu mapped=%zu\n",
           sessions, memory.uordblks, memory.hblkhd);
}

int main(void)
{
    const unsigned warmup = 32;
    const unsigned phase_sessions = 64;
    for (unsigned i = 0; i < warmup; ++i)
        if (!run_session()) return 1;
    sample_heap(0);
    for (unsigned phase = 1; phase <= 4; ++phase) {
        for (unsigned i = 0; i < phase_sessions; ++i)
            if (!run_session()) return 1;
        sample_heap(phase * phase_sessions);
    }
    return 0;
}
