/* Original guest exercising the built-in VMU firmware read and write services. */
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
#include <evmu/hw/evmu_pic.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_rom.h>
#include <evmu/hw/evmu_sfr.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

#define DIRECT(op, address) ((op) | (((address) >> 8) & 1)), ((address) & 255)
#define MOVE(address, value) DIRECT(EVMU_OPCODE_MOV, address), (value)
#define JMP(address) EVMU_OPCODE_JMPF, ((address) >> 8), ((address) & 255)
#define BIOS_GATE(address) MOVE(EVMU_ADDRESS_SFR_EXT, 0), JMP(address)
enum { READ_GATE = 0x300, WRITE_GATE = 0x310, BOOT = 0x400, POLL = 0x440, WRITE = 0x480, PAGE = 0x500,
       STATUS_BYTE = 0x31, PENDING = 0x7f, FIRST_SAVED = 0x35 };
static const uint8_t vector[] = {JMP(BOOT)};
/* A button can already be held when the firmware hands the CPU to the
 * guest. Return to the interrupted startup code and poll buttons there. */
static const uint8_t p3_handler[] = {MOVE(EVMU_ADDRESS_SFR_P3INT, 0), EVMU_OPCODE_RETI};
/* The firmware dispatcher resumes at the fixed return addresses. */
static const uint8_t read_gate[] = {BIOS_GATE(EVMU_BIOS_SUBROUTINE_FM_PRD_EX)};
static const uint8_t read_return[] = {JMP(POLL)};
static const uint8_t write_gate[] = {BIOS_GATE(EVMU_BIOS_SUBROUTINE_FM_WRT_EX)};
static const uint8_t write_return[] = {
    DIRECT(EVMU_OPCODE_ST, STATUS_BYTE), MOVE(EVMU_ADDRESS_USER_FMBANK, 0),
    JMP(READ_GATE)
};
static const uint8_t boot[] = {
    MOVE(EVMU_ADDRESS_SFR_IE, 0),
    MOVE(EVMU_ADDRESS_SFR_OCR, 0),
    MOVE(EVMU_ADDRESS_SFR_P3DDR, 0),
    MOVE(EVMU_ADDRESS_SFR_XBNK, 0),
    MOVE(STATUS_BYTE, PENDING),
    MOVE(EVMU_ADDRESS_USER_FMBANK, 0),
    MOVE(EVMU_ADDRESS_USER_FMADD_H, PAGE >> 8),
    MOVE(EVMU_ADDRESS_USER_FMADD_L, PAGE & 255),
    JMP(READ_GATE)
};
static const uint8_t poll[] = {
    DIRECT(EVMU_OPCODE_LD, EVMU_ADDRESS_USER_FM_RET_BASE),
    DIRECT(EVMU_OPCODE_ST, EVMU_ADDRESS_SEGMENT_XRAM_BASE),
    DIRECT(EVMU_OPCODE_LD, EVMU_ADDRESS_SFR_P3),
    EVMU_OPCODE_ANDI, 0x30, EVMU_OPCODE_XORI, 0x30,
    EVMU_OPCODE_BZ, (uint8_t)-8,
    JMP(WRITE)
};
static const uint8_t writer[] = {
    /* B deliberately selects an unsupported bank, to exercise a rejected write. */
    DIRECT(EVMU_OPCODE_LD, EVMU_ADDRESS_SFR_P3), EVMU_OPCODE_ANDI, EVMU_SFR_P3_B_MASK,
    EVMU_OPCODE_BNZ, 3, MOVE(EVMU_ADDRESS_USER_FMBANK, 1),
    MOVE(0x00, EVMU_ADDRESS_USER_FM_RET_BASE), MOVE(0x21, EVMU_ADDRESS_USER_FM_RET_SIZE),
    MOVE(EVMU_ADDRESS_SFR_ACC, FIRST_SAVED),
    EVMU_OPCODE_ST_IND, EVMU_OPCODE_ADDI, 1, DIRECT(EVMU_OPCODE_INC, 0x00),
    DIRECT(EVMU_OPCODE_DBNZ, 0x21), (uint8_t)-8,
    JMP(WRITE_GATE)
};

static int seed_fixture(EvmuDevice *device)
{
    if (!GBL_RESULT_SUCCESS(EvmuFat_format(EVMU_FAT(device->pFileMgr), NULL)))
        return 0;
    uint8_t file[3 * EVMU_FAT_BLOCK_SIZE] = {0};
    const EvmuVms header = {.vmuDesc = "Save lamp", .dcDesc = "Authored VMU save diagnostic",
                            .creatorApp = "Guest Save"};
    memcpy(file, vector, sizeof vector);
    memcpy(file + EVMU_ISR_ADDR_P3, p3_handler, sizeof p3_handler);
    memcpy(file + READ_GATE, read_gate, sizeof read_gate);
    memcpy(file + 0x125, read_return, sizeof read_return);
    memcpy(file + WRITE_GATE, write_gate, sizeof write_gate);
    memcpy(file + 0x105, write_return, sizeof write_return);
    memcpy(file + EVMU_FAT_GAME_VMS_HEADER_OFFSET, &header, sizeof header);
    memcpy(file + BOOT, boot, sizeof boot);
    memcpy(file + POLL, poll, sizeof poll);
    memcpy(file + WRITE, writer, sizeof writer);
    EvmuNewFileInfo game = {.name = "SAVE-LAMP", .bytes = sizeof file,
                            .type = EVMU_FILE_TYPE_GAME, .copy = EVMU_COPY_ALLOWED};
    return EvmuFileManager_alloc(device->pFileMgr, &game, file) != NULL;
}

static int flash_page(EvmuFlash *flash, uint8_t *page)
{
    size_t bytes = EVMU_ADDRESS_USER_FM_RET_SIZE;
    return GBL_RESULT_SUCCESS(EvmuFlash_readBytes(flash, PAGE, page, &bytes)) &&
           bytes == EVMU_ADDRESS_USER_FM_RET_SIZE;
}

static int fixture_code(EvmuFlash *flash)
{
    const struct {
        EvmuAddress start;
        const uint8_t *code;
        size_t bytes;
    } chunks[] = {
        {0, vector, sizeof vector}, {EVMU_ISR_ADDR_P3, p3_handler, sizeof p3_handler},
        {WRITE_GATE, write_gate, sizeof write_gate},
        {0x105, write_return, sizeof write_return}, {READ_GATE, read_gate, sizeof read_gate},
        {0x125, read_return, sizeof read_return}, {BOOT, boot, sizeof boot},
        {POLL, poll, sizeof poll}, {WRITE, writer, sizeof writer},
    };
    uint8_t actual[EVMU_FAT_BLOCK_SIZE];
    for (unsigned i = 0; i < sizeof chunks / sizeof *chunks; ++i) {
        size_t bytes = chunks[i].bytes;
        if (!GBL_RESULT_SUCCESS(EvmuFlash_readBytes(flash, chunks[i].start, actual, &bytes)) ||
            bytes != chunks[i].bytes || memcmp(actual, chunks[i].code, bytes))
            return 0;
    }
    return 1;
}

static int inspect_guest(EvmuDevice *device, struct host_vmu_clock *clock)
{
    uint8_t page[EVMU_ADDRESS_USER_FM_RET_SIZE];
    if (!flash_page(device->pFlash, page) || host_vmu_clock_advance(clock, device, HOST_VMU_QUANTUM_NS))
        return 0;
    for (unsigned i = 0; i < sizeof page; ++i)
        if (EvmuRam_readData(device->pRam, EVMU_ADDRESS_USER_FM_RET_BASE + i) != page[i])
            return 0;
    const int lit = (page[0] & 0x20) != 0;
    if (!!EvmuLcd_pixel(device->pLcd, 2, 0) != lit)
        return 0;
    printf("Guest firmware read %u bytes; first=%02X; saved indicator=%d\n",
           (unsigned)sizeof page, (unsigned)page[0], lit);
    return 1;
}

static int exercise_write(EvmuDevice *device, struct host_vmu_clock *clock, int reject)
{
    uint8_t before[EVMU_ADDRESS_USER_FM_RET_SIZE], after[EVMU_ADDRESS_USER_FM_RET_SIZE];
    if (!flash_page(device->pFlash, before))
        return 0;
    device->pGamepad->a = !reject;
    device->pGamepad->b = reject;
    unsigned step;
    for (step = 2; step < 12; ++step) {
        if (host_vmu_clock_advance(clock, device, step * HOST_VMU_QUANTUM_NS))
            return 0;
        if (EvmuRam_readData(device->pRam, STATUS_BYTE) != PENDING)
            break;
    }
    device->pGamepad->a = 0;
    device->pGamepad->b = 0;
    if (step == 12 || host_vmu_clock_advance(clock, device, (step + 1) * HOST_VMU_QUANTUM_NS) ||
        !flash_page(device->pFlash, after))
        return 0;

    const uint8_t status = EvmuRam_readData(device->pRam, STATUS_BYTE);
    if (reject)
        return status == 0xff && !memcmp(before, after, sizeof before);
    if (status != 0)
        return 0;
    for (unsigned i = 0; i < sizeof after; ++i) {
        if (after[i] != (uint8_t)(FIRST_SAVED + i) ||
            EvmuRam_readData(device->pRam, EVMU_ADDRESS_USER_FM_RET_BASE + i) != after[i])
            return 0;
    }
    return EvmuLcd_pixel(device->pLcd, 2, 0);
}

static int exercise_held_at_boot(EvmuDevice *device, struct host_vmu_clock *clock, int legacy)
{
    uint8_t original[3 * EVMU_FAT_BLOCK_SIZE], actual[sizeof original];
    EvmuFlash *flash = device->pFlash;
    size_t bytes = sizeof original;
    if (legacy) {
        const uint8_t empty_vector[sizeof p3_handler] = {0};
        size_t vector_bytes = sizeof empty_vector;
        if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(flash, EVMU_ISR_ADDR_P3, empty_vector, &vector_bytes)) ||
            vector_bytes != sizeof empty_vector)
            return 0;
    }
    if (!GBL_RESULT_SUCCESS(EvmuFlash_readBytes(flash, 0, original, &bytes)) || bytes != sizeof original)
        return 0;

    /* The old image fell through from the empty interrupt vector and used
     * address zero. The fixed image must update only its intended page. */
    const size_t offset = legacy ? 0 : PAGE;
    for (unsigned i = 0; i < EVMU_ADDRESS_USER_FM_RET_SIZE; ++i)
        original[offset + i] = (uint8_t)(FIRST_SAVED + i);

    device->pGamepad->a = 1;
    for (unsigned step = 1; step <= 128; ++step) {
        if (host_vmu_clock_advance(clock, device, step * HOST_VMU_QUANTUM_NS))
            return 0;
        bytes = sizeof actual;
        if (!GBL_RESULT_SUCCESS(EvmuFlash_readBytes(flash, 0, actual, &bytes)) || bytes != sizeof actual)
            return 0;
        if (!memcmp(actual, original, sizeof actual)) {
            puts(legacy ? "Empty startup interrupt vector wrote to address zero." :
                          "Held startup button wrote only the intended page.");
            return 1;
        }
    }
    return 0;
}

static int play(EvmuDevice *device, struct host_vmu_card *card, const wchar_t *mode)
{
    struct host_vmu_boot_program program;
    if (host_vmu_boot_from_card(device, &program) || strcmp(program.name, "SAVE-LAMP") ||
        program.blocks != 3 || !fixture_code(device->pFlash))
        return HOST_VMU_BOOT_CORE;
    struct host_vmu_clock clock;
    host_vmu_clock_start(&clock, 0);
    const int legacy = !wcscmp(mode, L"--boot-held-legacy");
    if (legacy || !wcscmp(mode, L"--boot-held"))
        return exercise_held_at_boot(device, &clock, legacy) ? 0 : HOST_VMU_BOOT_CORE;
    if (!inspect_guest(device, &clock))
        return HOST_VMU_BOOT_CORE;
    if (!wcscmp(mode, L"--read"))
        return 0;
    const int reject = !wcscmp(mode, L"--reject");
    if (!exercise_write(device, &clock, reject))
        return HOST_VMU_BOOT_CORE;
    puts(reject ? "Guest received the firmware error; flash page unchanged." :
                  "Guest firmware wrote and reread all 128 bytes.");
    return !wcscmp(mode, L"--commit") ? host_vmu_card_checkpoint(card) : 0;
}

int wmain(int argc, wchar_t **argv)
{
    if (argc != 3)
        return 2;
    const wchar_t *mode = argv[1];
    const int seed = !wcscmp(mode, L"--seed");
    if (!seed && wcscmp(mode, L"--read") && wcscmp(mode, L"--reject") &&
        wcscmp(mode, L"--discard") && wcscmp(mode, L"--commit") &&
        wcscmp(mode, L"--boot-held") && wcscmp(mode, L"--boot-held-legacy"))
        return 2;
    int status = jp_vmu_store_initialize(argv[2]);
    if (status)
        return status;
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    struct host_vmu_card *card = NULL;
    if (!device)
        status = HOST_VMU_BOOT_CORE;
    if (!status && seed)
        status = jp_vmu_store_create(0);
    if (!status)
        status = host_vmu_card_attach(device->pFlash, 0, &card);
    if (!status)
        status = seed ? (seed_fixture(device) ? host_vmu_card_checkpoint(card) : HOST_VMU_BOOT_CORE)
                      : play(device, card, mode);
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
        fprintf(stderr, "VMU guest save status %d\n", status);
    return status;
}
