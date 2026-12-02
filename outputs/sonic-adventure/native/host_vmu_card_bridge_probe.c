/* Synthetic card handoff test. */
#include "host_vmu_card_bridge.h"
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_device.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_address_space.h>
#include <stdio.h>
#include <wchar.h>

static int guest_and_flash(EvmuDevice *device)
{
    const EvmuPc start = 0x400;
    const uint8_t cross_bank[] = {0x91, 0x72};
    const uint8_t final = 0x53;
    size_t bytes = sizeof cross_bank;

    if (!GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) ||
        !GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, EVMU_ADDRESS_SFR_ACC, 1)))
        return 0;
    EvmuCpu_setPc(device->pCpu, start);
    for (unsigned i = 0; i < 3; ++i)
        if (!GBL_RESULT_SUCCESS(EvmuCpu_runNext(device->pCpu)))
            return 0;
    if (EvmuCpu_pc(device->pCpu) != start + 5 || EvmuRam_readData(device->pRam, 0x21) != 0x41)
        return 0;
    if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(device->pFlash, 0xffff, cross_bank, &bytes)) ||
        bytes != sizeof cross_bank)
        return 0;
    bytes = 1;
    return GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(device->pFlash, 0x1ffff, &final, &bytes)) &&
           bytes == 1;
}

static int await_parent(const wchar_t *marker)
{
    FILE *file = _wfopen(marker, L"wb");
    if (!file || fclose(file))
        return 0;
    return getchar() == '\n';
}

int wmain(int argc, wchar_t **argv)
{
    if (argc != 4)
        return 1;

    int status = jp_vmu_store_initialize(argv[1]);
    if (status)
        return status;
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    struct host_vmu_card *card = NULL;
    if (!device) {
        jp_vmu_store_shutdown();
        return 101;
    }

    const wchar_t *mode = argv[2];
    status = host_vmu_card_attach(device->pFlash, 0, &card);
    if (status != JP_VMU_OK)
        goto done;
    status = 102;
    if (!guest_and_flash(device))
        goto done;

    if (wcscmp(mode, L"hold") == 0) {
        status = await_parent(argv[3]) ? 0 : 103;
        goto done;
    }
    if (wcscmp(mode, L"discard") == 0) {
        status = 0;
        goto done;
    }

    status = host_vmu_card_checkpoint(card);
    if (wcscmp(mode, L"retry") == 0) {
        if (status != JP_VMU_IO || !await_parent(argv[3])) {
            status = 104;
            goto done;
        }
        jp_vmu_store_clear_error();
        status = host_vmu_card_checkpoint(card);
    }
    if (status == JP_VMU_OK) {
        const uint8_t second = 0x34;
        size_t bytes = 1;
        if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(device->pFlash, 0, &second, &bytes)) ||
            bytes != 1)
            status = 105;
        else
            status = host_vmu_card_checkpoint(card);
    }

done:
    if (card) {
        int close_status = host_vmu_card_detach(card);
        if (status == JP_VMU_OK)
            status = close_status;
    }
    GBL_UNREF(device);
    const int shutdown_status = jp_vmu_store_shutdown();
    if (status != JP_VMU_OK)
        fprintf(stderr, "VMU card probe status %d\n", status);
    return status != JP_VMU_OK ? status : shutdown_status;
}
