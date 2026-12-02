/* Format a synthetic card, then directly boot an authored program from its GAME file. */
#include "host_vmu_boot.h"
#include "host_vmu_card_bridge.h"
#include "host_vmu_clock.h"

#include <evmu/fs/evmu_fat.h>
#include <evmu/fs/evmu_file_manager.h>
#include <evmu/fs/evmu_vms.h>
#include <evmu/hw/evmu_address_space.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_gamepad.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_lcd.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_sfr.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

#define DIRECT(op, address) ((op) | (((address) >> 8) & 1)), ((address) & 255)
#define MOVE(address, value) DIRECT(EVMU_OPCODE_MOV, address), (value)
enum { BODY = 0x400, MARKER_ADDR = 0x39 };
static const uint8_t vector[] = {EVMU_OPCODE_JMPF, BODY >> 8, BODY & 255};
static const uint8_t guest[] = {
    MOVE(EVMU_ADDRESS_SFR_IE, 0),
    MOVE(EVMU_ADDRESS_SFR_OCR, 0),
    MOVE(EVMU_ADDRESS_SFR_P3DDR, 0),
    MOVE(EVMU_ADDRESS_SFR_XBNK, 0),
    MOVE(MARKER_ADDR, 0xa7),
    DIRECT(EVMU_OPCODE_LD, EVMU_ADDRESS_SFR_P3),
    EVMU_OPCODE_XORI, 0xff,
    DIRECT(EVMU_OPCODE_ST, EVMU_ADDRESS_SEGMENT_XRAM_BASE),
    EVMU_OPCODE_BR, (uint8_t)-8
};

static int format_fixture(EvmuDevice *device)
{
    if (!GBL_RESULT_SUCCESS(EvmuFat_format(EVMU_FAT(device->pFileMgr), NULL)))
        return 0;

    uint8_t file[3 * EVMU_FAT_BLOCK_SIZE] = {0};
    const EvmuVms header = {.vmuDesc = "Boot lamp", .dcDesc = "Authored VMU boot diagnostic",
                            .creatorApp = "Boot Probe"};
    memcpy(file, vector, sizeof vector);
    memcpy(file + EVMU_FAT_GAME_VMS_HEADER_OFFSET, &header, sizeof header);
    memcpy(file + BODY, guest, sizeof guest);

    EvmuNewFileInfo game = {.name = "BOOT-LAMP", .bytes = sizeof file,
                            .type = EVMU_FILE_TYPE_GAME, .copy = EVMU_COPY_ALLOWED};
    EvmuNewFileInfo data = {.name = "NOTE", .bytes = EVMU_FAT_BLOCK_SIZE,
                            .type = EVMU_FILE_TYPE_DATA, .copy = EVMU_COPY_ALLOWED};
    const uint8_t unrelated[EVMU_FAT_BLOCK_SIZE] = {0};
    return EvmuFileManager_alloc(device->pFileMgr, &game, file) &&
           EvmuFileManager_alloc(device->pFileMgr, &data, unrelated);
}

static int boot_and_run(EvmuDevice *device)
{
    const EvmuPc sentinel = 0x0270;
    EvmuCpu_setPc(device->pCpu, sentinel);
    struct host_vmu_boot_program program = {0};
    const enum host_vmu_boot_status status = host_vmu_boot_from_card(device, &program);
    if (status) {
        if (EvmuCpu_pc(device->pCpu) != sentinel || program.name[0] || program.blocks)
            return HOST_VMU_BOOT_CORE;
        return status;
    }
    if (strcmp(program.name, "BOOT-LAMP") || program.blocks != 3 || EvmuCpu_pc(device->pCpu) != 0 ||
        !GBL_RESULT_SUCCESS(EvmuCpu_runNext(device->pCpu)) || EvmuCpu_pc(device->pCpu) != BODY)
        return HOST_VMU_BOOT_CORE;
    struct host_vmu_clock clock;
    host_vmu_clock_start(&clock, 0);
    device->pGamepad->a = 1;
    if (host_vmu_clock_advance(&clock, device, HOST_VMU_QUANTUM_NS) != HOST_VMU_CLOCK_OK ||
        EvmuRam_readData(device->pRam, MARKER_ADDR) != 0xa7 ||
        !EvmuLcd_pixel(device->pLcd, 3, 0))
        return HOST_VMU_BOOT_CORE;
    device->pGamepad->a = 0;
    if (host_vmu_clock_advance(&clock, device, 2 * HOST_VMU_QUANTUM_NS) != HOST_VMU_CLOCK_OK ||
        EvmuLcd_pixel(device->pLcd, 3, 0))
        return HOST_VMU_BOOT_CORE;
    puts("BOOT-LAMP: reset vector, guest RAM marker, A press and LCD release verified.");
    return 0;
}

int wmain(int argc, wchar_t **argv)
{
    if (argc != 3)
        return 2;
    const int seed = !wcscmp(argv[1], L"--seed");
    if (!seed && wcscmp(argv[1], L"--boot"))
        return 2;
    int status = jp_vmu_store_initialize(argv[2]);
    if (status)
        return status;
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    struct host_vmu_card *card = NULL;
    if (!device) {
        status = HOST_VMU_BOOT_CORE;
        goto done;
    }
    if (seed) {
        status = jp_vmu_store_create(0);
        if (status)
            goto done;
    }
    status = host_vmu_card_attach(device->pFlash, 0, &card);
    if (status)
        goto done;
    if (!seed)
        status = boot_and_run(device);
    else if (format_fixture(device))
        status = host_vmu_card_checkpoint(card);
    else
        status = HOST_VMU_BOOT_CORE;
done:
    if (card) {
        int close_status = host_vmu_card_detach(card);
        if (!status)
            status = close_status;
    }
    if (device)
        GBL_UNREF(device);
    int shutdown_status = jp_vmu_store_shutdown();
    if (!status)
        status = shutdown_status;
    if (status)
        fprintf(stderr, "VMU boot status %d\n", status);
    return status;
}
