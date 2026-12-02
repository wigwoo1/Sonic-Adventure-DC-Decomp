/* Authors' own short VMU program. No game or firmware image is required. */
#include <evmu/hw/evmu_address_space.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_device.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_sfr.h>
#include <stdint.h>
#include <stdio.h>

static int run_guest(uint8_t input, uint8_t expected)
{
    static const uint8_t program[] = {
        EVMU_OPCODE_LD, 0x20,
        EVMU_OPCODE_ADDI, 0x23,
        EVMU_OPCODE_ST, 0x21,
        EVMU_OPCODE_INC, 0x21,
        EVMU_OPCODE_NOP,
    };
    const EvmuPc start = 0x0400;
    size_t size = sizeof program;
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    if (!device) return 0;
    int passed = 0;
    if (!GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) ||
        !GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(device->pFlash, start, program, &size)) ||
        size != sizeof program ||
        !GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, 0x20, input))) goto done;

    EvmuCpu_setPc(device->pCpu, start);
    for (unsigned i = 0; i < 5; ++i)
        if (!GBL_RESULT_SUCCESS(EvmuCpu_runNext(device->pCpu))) goto done;

    const EvmuPc next = EvmuCpu_pc(device->pCpu);
    const uint8_t output = EvmuRam_readData(device->pRam, 0x21);
    const uint8_t accumulator = EvmuRam_readData(device->pRam, EVMU_ADDRESS_SFR_ACC);
    printf("guest: input=%u output=%u accumulator=%u pc=%u\n",
           (unsigned)input, (unsigned)output, (unsigned)accumulator, (unsigned)next);
    passed = next == start + sizeof program && output == expected &&
             accumulator == (uint8_t)(expected - 1);

done:
    GBL_UNREF(device);
    return passed;
}

int main(void)
{
    if (!run_guest(0x19, 0x3d) || !run_guest(0xfe, 0x22)) return 1;
    puts("Authored VMU program passed both arithmetic and memory cases.");
    return 0;
}
