/* Native Windows VMU session diagnostic. Runs only an authored NOP. */
#include <evmu/hw/evmu_buzzer.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_device.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_gamepad.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_lcd.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/types/evmu_imemory.h>
#include <gimbal/utils/gimbal_ref.h>
#include <malloc.h>
#include <stdio.h>
#include <string.h>
#include <windows.h>

static int guest_session(void)
{
    const EvmuPc start = 0x0400;
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    if (!device) return 0;

    int passed = 0;
    if (GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) &&
        GBL_RESULT_SUCCESS(EvmuFlash_writeByte(device->pFlash, start, EVMU_OPCODE_NOP))) {
        EvmuCpu_setPc(device->pCpu, start);
        passed = GBL_RESULT_SUCCESS(EvmuCpu_runNext(device->pCpu)) &&
                 EvmuCpu_pc(device->pCpu) == start + 1;
    }
    return GBL_UNREF(device) == 0 && passed;
}

static int sample_heap(unsigned sessions)
{
    HEAP_SUMMARY summary = {0};
    summary.cb = sizeof summary;
    if (!HeapSummary((HANDLE)_get_heap_handle(), 0, &summary)) {
        fprintf(stderr, "HeapSummary failed: %lu\n", (unsigned long)GetLastError());
        return 0;
    }
    printf("windows heap: sessions=%u allocated=%zu refs=%u\n",
           sessions, (size_t)summary.cbAllocated, (unsigned)GblRef_activeCount());
    return 1;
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
    if (!sample_heap(0)) goto finish;
    for (unsigned i = 1; i <= 256; ++i) {
        if (!guest_session()) goto finish;
        if (i % 64 == 0 && !sample_heap(i)) goto finish;
    }
    status = 0;
finish:
    while (held) GblClass_unrefDefault(classes[--held]);
    if (status == 0) puts("All 288 Windows guest sessions passed.");
    return status;
}
