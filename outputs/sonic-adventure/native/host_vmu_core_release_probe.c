/* Compare device teardown with and without host-owned VMU class references. */
#include <evmu/hw/evmu_buzzer.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_device.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_gamepad.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_lcd.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/types/evmu_imemory.h>
#include <malloc.h>
#include <stdio.h>
#include <string.h>

static int guest_session(void)
{
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    if (!device) return 0;
    const EvmuPc start = 0x0400;
    const EvmuWord nop = EVMU_OPCODE_NOP;
    int passed = 0;
    if (GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) &&
        GBL_RESULT_SUCCESS(EvmuFlash_writeByte(device->pFlash, start, nop))) {
        EvmuCpu_setPc(device->pCpu, start);
        passed = GBL_RESULT_SUCCESS(EvmuCpu_runNext(device->pCpu)) &&
                 EvmuCpu_pc(device->pCpu) == start + 1;
    }
    GBL_UNREF(device);
    return passed;
}

static void heap(unsigned sessions)
{
    const struct mallinfo2 value = mallinfo2();
    printf("release: sessions=%u in_use=%zu mapped=%zu\n", sessions, value.uordblks, value.hblkhd);
}

int main(int argc, char **argv)
{
    if (argc != 1 && (argc != 2 || strcmp(argv[1], "--hold-classes"))) return 2;
    enum { CLASS_COUNT = 5 };
    GblClass *classes[CLASS_COUNT];
    unsigned held = 0;
    int status = 1;
    if (argc == 2) {
        const GblType types[CLASS_COUNT] = {EvmuIMemory_type(), EvmuCpu_type(), EvmuLcd_type(),
                                           EvmuBuzzer_type(), EvmuGamepad_type()};
        for (; held < CLASS_COUNT; ++held) {
            classes[held] = GblClass_refDefault(types[held]);
            if (!classes[held]) goto finish;
        }
    }
    for (unsigned i = 0; i < 32; ++i)
        if (!guest_session()) goto finish;
    heap(0);
    for (unsigned i = 1; i <= 256; ++i) {
        if (!guest_session()) goto finish;
        if (i % 64 == 0) heap(i);
    }
    status = 0;
finish:
    while (held) GblClass_unrefDefault(classes[--held]);
    if (status == 0) puts("All 288 guest sessions passed.");
    return status;
}
