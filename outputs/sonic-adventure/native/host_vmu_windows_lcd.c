/* An original VMU button diagnostic presented in a native Windows window. */
#include <windows.h>
#include <evmu/hw/evmu_address_space.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_device.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_gamepad.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_lcd.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_rom.h>
#include <evmu/hw/evmu_sfr.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "host_vmu_card_bridge.h"
#include "host_vmu_clock.h"
#include "host_vmu_audio.h"
#include "host_vmu_boot.h"
#include "jp_native_audio.h"

#define DIRECT(op, address) ((op) | (((address) >> 8) & 1)), ((address) & 255)
#define MOVE(address, value) DIRECT(EVMU_OPCODE_MOV, address), (value)
#define XRAM(row, col) (0x180 + ((row) % 16 / 2) * 16 + ((row) % 2) * 6 + (col))
/* Dark lamp outline by default. A low port pin fills its lamp. */
#define LAMP(mask, row, col) \
    DIRECT(EVMU_OPCODE_LD, EVMU_ADDRESS_SFR_P3), EVMU_OPCODE_ANDI, (mask), \
    EVMU_OPCODE_BZ, 5, MOVE(EVMU_ADDRESS_SFR_ACC, 0x42), EVMU_OPCODE_BR, 3, \
    MOVE(EVMU_ADDRESS_SFR_ACC, 0x7e), MOVE(XRAM(row, col), 0x7e), \
    DIRECT(EVMU_OPCODE_ST, XRAM((row) + 1, col)), DIRECT(EVMU_OPCODE_ST, XRAM((row) + 2, col)), \
    DIRECT(EVMU_OPCODE_ST, XRAM((row) + 3, col)), MOVE(XRAM((row) + 4, col), 0x7e)

static const uint8_t guest_program[] = {
    MOVE(EVMU_ADDRESS_SFR_P3DDR, 0),
    MOVE(EVMU_ADDRESS_SFR_XBNK, 0),
    LAMP(EVMU_SFR_P3_UP_MASK, 9, 1),
    LAMP(EVMU_SFR_P3_DOWN_MASK, 9, 2),
    LAMP(EVMU_SFR_P3_LEFT_MASK, 9, 3),
    LAMP(EVMU_SFR_P3_RIGHT_MASK, 9, 4),
    MOVE(EVMU_ADDRESS_SFR_XBNK, 1),
    LAMP(EVMU_SFR_P3_A_MASK, 18, 1),
    LAMP(EVMU_SFR_P3_B_MASK, 18, 2),
    LAMP(EVMU_SFR_P3_MODE_MASK, 18, 3),
    LAMP(EVMU_SFR_P3_SLEEP_MASK, 18, 4),
};

enum { SAVE_OFFSET = 0x18000, SAVE_BYTES = EVMU_FLASH_PROGRAM_BYTE_COUNT };
#define FLASH_ADDRESS(address) MOVE(EVMU_ADDRESS_SFR_TRH, ((address) >> 8) & 255), \
    MOVE(EVMU_ADDRESS_SFR_TRL, (address) & 255)
#define FLASH_UNLOCK(address, value) FLASH_ADDRESS(address), MOVE(EVMU_ADDRESS_SFR_ACC, value), EVMU_OPCODE_STF
/* Authored ROM routine. Complete a page program before control returns to Windows. */
static const uint8_t save_program[] = {
    MOVE(EVMU_ADDRESS_SFR_FPR, EVMU_SFR_FPR_UNLOCK_MASK),
    FLASH_UNLOCK(EVMU_FLASH_PROGRAM_STATE_0_ADDRESS, EVMU_FLASH_PROGRAM_STATE_0_VALUE),
    FLASH_UNLOCK(EVMU_FLASH_PROGRAM_STATE_1_ADDRESS, EVMU_FLASH_PROGRAM_STATE_1_VALUE),
    FLASH_UNLOCK(EVMU_FLASH_PROGRAM_STATE_2_ADDRESS, EVMU_FLASH_PROGRAM_STATE_2_VALUE),
    MOVE(EVMU_ADDRESS_SFR_FPR, EVMU_SFR_FPR_ADDR_MASK),
    FLASH_ADDRESS(SAVE_OFFSET),
    MOVE(0x22, SAVE_BYTES),
    DIRECT(EVMU_OPCODE_LD, EVMU_ADDRESS_SFR_P3), EVMU_OPCODE_XORI, 0xff,
    EVMU_OPCODE_STF,
    DIRECT(EVMU_OPCODE_INC, EVMU_ADDRESS_SFR_TRL),
    DIRECT(EVMU_OPCODE_DBNZ, 0x22), (uint8_t)-6,
};
/* These ROM subroutines configure the diagnostic buzzer through guest I/O. */
#define TONE(reload, compare) \
    MOVE(EVMU_ADDRESS_SFR_T1CNT, 0), MOVE(EVMU_ADDRESS_SFR_P1, 0), \
    MOVE(EVMU_ADDRESS_SFR_P1DDR, EVMU_SFR_P1DDR_P17DDR_MASK), \
    MOVE(EVMU_ADDRESS_SFR_P1FCR, EVMU_SFR_P1FCR_P17FCR_MASK), \
    MOVE(EVMU_ADDRESS_SFR_T1LR, reload), MOVE(EVMU_ADDRESS_SFR_T1LC, compare), \
    MOVE(EVMU_ADDRESS_SFR_T1CNT, EVMU_SFR_T1CNT_T1LRUN_MASK | EVMU_SFR_T1CNT_ELDT1C_MASK)
static const uint8_t sound_a[] = {TONE(244, 250)};
static const uint8_t sound_b[] = {TONE(238, 247)};
static const uint8_t sound_off[] = {MOVE(EVMU_ADDRESS_SFR_T1CNT, 0)};
static const unsigned char legacy_card_id[] = "Host VMU LCD diagnostic card v1";
static const unsigned char card_id[] = "Host VMU LCD diagnostic card v2";
static const WPARAM keys[] = {VK_UP, VK_DOWN, VK_LEFT, VK_RIGHT, 'Z', 'X', 'M', 'S'};
enum { GUEST_START = 0x400, SAVE_START = 0x800,
       SOUND_A_START = SAVE_START + sizeof save_program,
       SOUND_B_START = SOUND_A_START + sizeof sound_a,
       SOUND_OFF_START = SOUND_B_START + sizeof sound_b };
static const uint8_t guest_loop[] = {EVMU_OPCODE_JMPF, GUEST_START >> 8, GUEST_START & 255};
enum { LCD_W = EVMU_LCD_PIXEL_WIDTH, LCD_H = EVMU_LCD_PIXEL_HEIGHT, FOOTER = 76 };
enum { WIDGET_WIDTH = 238, WIDGET_HEIGHT = 195, WIDGET_FOOTER = 40 };
enum { SOUND_FRAMES = HOST_VMU_AUDIO_RATE / 250, SOUND_TIMEOUT_MS = 5000 };
_Static_assert(HOST_VMU_QUANTUM_NS == 4000000, "VMU sound block duration");
static const COLORREF panel = RGB(21, 29, 28);
static const COLORREF lit = RGB(37, 54, 39);
static const COLORREF unlit = RGB(185, 207, 154);

struct view {
    EvmuDevice *device;
    struct host_vmu_card *card;
    struct host_vmu_boot_program boot_program;
    struct host_vmu_clock clock;
    struct host_vmu_audio audio;
    FILE *audio_capture;
    int audio_enabled;
    int audio_owner;
    int audio_status;
    int audio_muted;
    int boot_mode;
    int boot_write;
    int save_on_close;
    int boot_saved;
    int compact;
    int restore_maximized;
    RECT restore_window;
    unsigned tone;
    uint64_t qpc_origin;
    uint64_t qpc_frequency;
    int legacy_card;
    unsigned keys;
    int failed;
    int save_status;
    uint8_t saved_keys;
};

struct lcd_layout {
    int x, y, scale;
};

static struct lcd_layout layout(int width, int height, int compact)
{
    int scale = (width - 24) / LCD_W;
    int y_scale = (height - (compact ? WIDGET_FOOTER : FOOTER) - 24) / LCD_H;
    if (y_scale < scale)
        scale = y_scale;
    if (scale < 1)
        scale = 1;
    return (struct lcd_layout){(width - LCD_W * scale) / 2, 12, scale};
}

static int run_guest(EvmuDevice *device, EVMU_PROGRAM_SRC source, EvmuPc start,
                     size_t length, unsigned budget)
{
    if (!GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, source)))
        return 0;
    EvmuCpu *cpu = device->pCpu;
    const EvmuPc end = start + length;
    EvmuCpu_setPc(cpu, start);
    for (unsigned i = 0; i < budget; ++i) {
        if (!GBL_RESULT_SUCCESS(EvmuCpu_runNext(cpu)))
            return 0;
        const EvmuPc pc = EvmuCpu_pc(cpu);
        if (pc == end)
            return 1;
        if (pc < start || pc > end)
            return 0;
    }
    return 0;
}

static void apply_buttons(struct view *view)
{
    EvmuGamepad *pad = view->device->pGamepad;
    const unsigned keys = view->keys;
    pad->up = !!(keys & EVMU_SFR_P3_UP_MASK);
    pad->down = !!(keys & EVMU_SFR_P3_DOWN_MASK);
    pad->left = !!(keys & EVMU_SFR_P3_LEFT_MASK);
    pad->right = !!(keys & EVMU_SFR_P3_RIGHT_MASK);
    pad->a = !!(keys & EVMU_SFR_P3_A_MASK);
    pad->b = !!(keys & EVMU_SFR_P3_B_MASK);
    pad->mode = !!(keys & EVMU_SFR_P3_MODE_MASK);
    pad->sleep = !!(keys & EVMU_SFR_P3_SLEEP_MASK);
}

static int begin_lcd_program(struct view *view)
{
    /* The standalone reset defaults to quartz. This diagnostic uses RC so
     * each lamp is refreshed within the usual host timer interval. */
    if (!GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(view->device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) ||
        !GBL_RESULT_SUCCESS(EvmuRam_writeData(view->device->pRam, EVMU_ADDRESS_SFR_OCR, 0)) ||
        !GBL_RESULT_SUCCESS(EvmuRam_writeData(view->device->pRam, EVMU_ADDRESS_SFR_IE, 0)))
        return 0;
    EvmuCpu_setPc(view->device->pCpu, GUEST_START);
    return 1;
}

static void submit_audio(void *context)
{
    struct view *view = context;
    if (!view->audio_enabled || view->audio_status)
        return;
    float samples[SOUND_FRAMES * HOST_VMU_AUDIO_CHANNELS];
    host_vmu_audio_render(&view->audio, view->device->pBuzzer, view->audio_muted, samples, SOUND_FRAMES);
    if (view->audio_capture && fwrite(samples, sizeof samples, 1, view->audio_capture) != 1) {
        view->audio_status = JP_AUDIO_IO;
        return;
    }
    int status = jp_audio_submit(samples, SOUND_FRAMES);
    /* An output overrun drops this packet. The guest still keeps its own time. */
    if (status != JP_AUDIO_QUEUE || view->audio_capture)
        view->audio_status = status;
}

static int change_tone(struct view *view)
{
    if (!view->audio_enabled || view->audio_status)
        return 1;
    const unsigned tone = view->keys & EVMU_SFR_P3_A_MASK ? 1 :
                          view->keys & EVMU_SFR_P3_B_MASK ? 2 : 0;
    if (tone == view->tone)
        return 1;
    const EvmuPc start = tone == 1 ? SOUND_A_START : tone == 2 ? SOUND_B_START : SOUND_OFF_START;
    const size_t length = tone == 1 ? sizeof sound_a : tone == 2 ? sizeof sound_b : sizeof sound_off;
    const int sound_ok = run_guest(view->device, EVMU_PROGRAM_SRC_ROM, start, length, 16);
    const int resumed = begin_lcd_program(view);
    if (!sound_ok)
        view->audio_status = JP_AUDIO_IO;
    view->tone = tone;
    return resumed;
}

static int advance_lcd(struct view *view, uint64_t now_ns)
{
    apply_buttons(view);
    if (!view->boot_mode && !change_tone(view))
        return 0;
    if (view->legacy_card)
        return run_guest(view->device, EVMU_PROGRAM_SRC_FLASH_BANK_0, GUEST_START,
                         sizeof guest_program, 128);
    return host_vmu_clock_advance(&view->clock, view->device, now_ns) == HOST_VMU_CLOCK_OK;
}

static int start_qpc(struct view *view)
{
    const uint64_t ns_per_second = 1000000000;
    LARGE_INTEGER now, freq;
    if (!QueryPerformanceCounter(&now) || now.QuadPart < 0 ||
        !QueryPerformanceFrequency(&freq) || freq.QuadPart <= 0 ||
        (uint64_t)freq.QuadPart > UINT64_MAX / ns_per_second)
        return 0;
    view->qpc_origin = (uint64_t)now.QuadPart;
    view->qpc_frequency = (uint64_t)freq.QuadPart;
    host_vmu_clock_start(&view->clock, 0);
    view->clock.after_quantum = submit_audio;
    view->clock.quantum_context = view;
    return 1;
}

static int advance_qpc(struct view *view)
{
    const uint64_t ns_per_second = 1000000000;
    LARGE_INTEGER now;
    if (!QueryPerformanceCounter(&now) || now.QuadPart < 0 ||
        (uint64_t)now.QuadPart < view->qpc_origin)
        return 0;
    const uint64_t ticks = (uint64_t)now.QuadPart - view->qpc_origin;
    const uint64_t seconds = ticks / view->qpc_frequency;
    const uint64_t fraction = (ticks % view->qpc_frequency) * ns_per_second / view->qpc_frequency;
    if (seconds > (UINT64_MAX - fraction) / ns_per_second)
        return 0;
    return advance_lcd(view, seconds * ns_per_second + fraction);
}

static void start_audio(struct view *view, int silent_test)
{
    if (view->legacy_card) {
        view->audio_status = JP_AUDIO_FORMAT;
        return;
    }
    const struct jp_audio_config config = {
        .bytes = sizeof config, .rate = HOST_VMU_AUDIO_RATE, .capacity_frames = 8192,
        .latency_ms = 40, .timeout_ms = SOUND_TIMEOUT_MS, .muted = !!silent_test, .gain = 1.0f
    };
    view->audio_status = jp_audio_open(&config);
    view->audio_owner = 1;
    view->clock.after_quantum = submit_audio;
    view->clock.quantum_context = view;
}

static int read_flash(EvmuFlash *flash, EvmuAddress start, void *out, size_t length)
{
    size_t bytes = length;
    return GBL_RESULT_SUCCESS(EvmuFlash_readBytes(flash, start, out, &bytes)) && bytes == length;
}

static int read_saved_buttons(EvmuFlash *flash, uint8_t *value)
{
    uint8_t page[SAVE_BYTES];
    if (!read_flash(flash, SAVE_OFFSET, page, sizeof page))
        return 0;
    for (size_t i = 1; i < sizeof page; ++i)
        if (page[i] != page[0])
            return 0;
    *value = page[0];
    return 1;
}

static int install_diagnostic_rom(EvmuRom *rom)
{
    /* The core dispatches to its built-in BIOS HLE until a ROM is loaded. */
    char directory[MAX_PATH], path[MAX_PATH];
    DWORD length = GetTempPathA(MAX_PATH, directory);
    if (!length || length >= MAX_PATH || !GetTempFileNameA(directory, "vmu", 0, path))
        return 0;

    static const uint8_t prefix[SAVE_START];
    FILE *file = fopen(path, "wb");
    int written = 0;
    if (file) {
        written = fwrite(prefix, sizeof prefix, 1, file) == 1 &&
                  fwrite(save_program, sizeof save_program, 1, file) == 1 &&
                  fwrite(sound_a, sizeof sound_a, 1, file) == 1 &&
                  fwrite(sound_b, sizeof sound_b, 1, file) == 1 &&
                  fwrite(sound_off, sizeof sound_off, 1, file) == 1;
        written = fclose(file) == 0 && written;
    }
    const int loaded = written && GBL_RESULT_SUCCESS(EvmuRom_loadBios(rom, path)) &&
                       EvmuRom_biosType(rom) == EVMU_BIOS_TYPE_UNKNOWN_IMAGE;
    DeleteFileA(path);
    return loaded;
}

static int configure_card(struct view *view)
{
    uint8_t marker[sizeof card_id], code[sizeof guest_program];
    EvmuFlash *flash = view->device->pFlash;
    if (!read_flash(flash, 0, marker, sizeof marker) ||
        !read_flash(flash, GUEST_START, code, sizeof code) || memcmp(code, guest_program, sizeof code) ||
        !read_saved_buttons(flash, &view->saved_keys))
        return 0;
    view->legacy_card = !memcmp(marker, legacy_card_id, sizeof marker);
    if (!view->legacy_card) {
        uint8_t loop[sizeof guest_loop];
        if (memcmp(marker, card_id, sizeof marker) ||
            !read_flash(flash, GUEST_START + sizeof guest_program, loop, sizeof loop) ||
            memcmp(loop, guest_loop, sizeof loop))
            return 0;
    }

    return install_diagnostic_rom(view->device->pRom);
}

static int save_card(struct view *view)
{
    uint8_t keys;
    apply_buttons(view);
    const int ran = run_guest(view->device, EVMU_PROGRAM_SRC_ROM, SAVE_START, sizeof save_program, 450);
    const int resumed = begin_lcd_program(view);
    if (!ran || !resumed) {
        fprintf(stderr, "VMU diagnostic firmware stopped at PC %04X\n",
                (unsigned)EvmuCpu_pc(view->device->pCpu));
        return HOST_VMU_FLASH_ERROR;
    }
    if (!read_saved_buttons(view->device->pFlash, &keys) || keys != view->keys) {
        fprintf(stderr, "VMU diagnostic firmware did not write the complete button page\n");
        return HOST_VMU_FLASH_ERROR;
    }
    jp_vmu_store_clear_error();
    int status = host_vmu_card_checkpoint(view->card);
    if (!status)
        view->saved_keys = keys;
    return status;
}

static int checkpoint_boot_program(struct view *view)
{
    if (EvmuRam_programSrc(view->device->pRam) != EVMU_PROGRAM_SRC_FLASH_BANK_0)
        return JP_VMU_STATE;
    jp_vmu_store_clear_error();
    const size_t writable_bytes = (size_t)view->boot_program.blocks * JP_VMU_BLOCK_BYTES;
    int status = host_vmu_card_checkpoint_prefix(view->card, writable_bytes);
    if (!status)
        view->boot_saved = 1;
    return status;
}

static void render(HDC dc, const RECT *client, const struct view *view)
{
    HBRUSH brush = GetStockObject(DC_BRUSH);
    SetDCBrushColor(dc, panel);
    FillRect(dc, client, brush);

    struct lcd_layout screen = layout(client->right, client->bottom, view->compact);
    RECT bounds = {screen.x, screen.y, screen.x + LCD_W * screen.scale,
                   screen.y + LCD_H * screen.scale};
    SetDCBrushColor(dc, unlit);
    FillRect(dc, &bounds, brush);
    SetDCBrushColor(dc, lit);
    for (int y = 0; y < LCD_H; ++y) {
        for (int x = 0; x < LCD_W; ++x) {
            if (EvmuLcd_pixel(view->device->pLcd, x, y)) {
                int left = screen.x + x * screen.scale;
                int top = screen.y + y * screen.scale;
                RECT pixel = {left, top, left + screen.scale, top + screen.scale};
                FillRect(dc, &pixel, brush);
            }
        }
    }
    HGDIOBJ prior_font = SelectObject(dc, GetStockObject(DEFAULT_GUI_FONT));
    SetBkMode(dc, TRANSPARENT);
    SetTextColor(dc, RGB(221, 233, 211));
    RECT caption = {0, bounds.bottom + 6, client->right, bounds.bottom + 24};
    if (view->compact) {
        DrawTextW(dc, L"F7: Full window", -1, &caption, DT_CENTER | DT_SINGLELINE);
        OffsetRect(&caption, 0, 18);
        if (view->card && (!view->boot_mode || view->boot_write)) {
            const wchar_t *save = L"F5: Save    F8: Save and close";
            if (view->save_status)
                save = L"Save failed · F8: Retry";
            else if (view->save_on_close)
                save = L"F5: Save    Close: Save and return";
            DrawTextW(dc, save, -1, &caption, DT_CENTER | DT_SINGLELINE);
        }
        SelectObject(dc, prior_font);
        return;
    }
    DrawTextW(dc, L"Arrow keys: Move     F7: Widget", -1, &caption, DT_CENTER | DT_SINGLELINE);
    OffsetRect(&caption, 0, 18);
    DrawTextW(dc, L"Z: A     X: B     M: Mode     S: Sleep", -1, &caption, DT_CENTER | DT_SINGLELINE);
    if (view->boot_mode) {
        OffsetRect(&caption, 0, 18);
        const wchar_t *text = L"Card program · Read-only session";
        if (view->boot_write) {
            if (view->save_status == JP_VMU_FORMAT)
                text = L"Save blocked · Changes outside the program file";
            else if (view->save_status)
                text = L"Save failed · F5 or F8: Retry";
            else if (view->save_on_close)
                text = L"F5: Save    Close: Save and return";
            else
                text = view->boot_saved ? L"Card saved    F8: Save and close" :
                                         L"F5: Save    F8: Save and close";
        }
        DrawTextW(dc, text, -1, &caption, DT_CENTER | DT_SINGLELINE);
    } else if (view->card) {
        wchar_t text[96];
        if (view->save_status)
            swprintf(text, 96, L"Save failed (%d). Press F5 or F8 to retry.", view->save_status);
        else
            swprintf(text, 96, L"Saved: %02X    F5: Save    F8: Save and close",
                     (unsigned)view->saved_keys);
        OffsetRect(&caption, 0, 18);
        DrawTextW(dc, text, -1, &caption, DT_CENTER | DT_SINGLELINE);
    }
    if (view->audio_enabled) {
        OffsetRect(&caption, 0, 18);
        const wchar_t *text = view->audio_status ? L"Audio unavailable" :
            view->audio_muted ? L"Audio muted    F6: Unmute" : L"Audio on    F6: Mute";
        DrawTextW(dc, text, -1, &caption, DT_CENTER | DT_SINGLELINE);
    }
    SelectObject(dc, prior_font);
}

static int pin_widget(HWND window, int x, int y)
{
    if (!SetWindowPos(window, HWND_TOPMOST, x, y, WIDGET_WIDTH, WIDGET_HEIGHT, SWP_NOACTIVATE))
        return 0;
    if (GetWindowLongPtrW(window, GWL_EXSTYLE) & WS_EX_TOPMOST)
        return 1;
    /* A newly created window can accept the placement without becoming topmost. */
    const UINT order_only = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE;
    return SetWindowPos(window, HWND_NOTOPMOST, 0, 0, 0, 0, order_only) &&
           SetWindowPos(window, HWND_TOPMOST, 0, 0, 0, 0, order_only) &&
           (GetWindowLongPtrW(window, GWL_EXSTYLE) & WS_EX_TOPMOST);
}

static void toggle_widget(HWND window, struct view *view)
{
    if (view->compact) {
        const RECT large = view->restore_window;
        view->compact = 0;
        if (!SetWindowPos(window, HWND_NOTOPMOST, large.left, large.top,
                          large.right - large.left, large.bottom - large.top, SWP_NOACTIVATE)) {
            view->compact = 1;
            return;
        }
        if (view->restore_maximized)
            ShowWindow(window, SW_MAXIMIZE);
    } else {
        MONITORINFO display = {.cbSize = sizeof display};
        if (!GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &display))
            return;
        view->restore_maximized = IsZoomed(window);
        if (view->restore_maximized)
            ShowWindow(window, SW_RESTORE);
        if (!GetWindowRect(window, &view->restore_window))
            return;
        RECT work = display.rcWork;
        int x = min(max(view->restore_window.left, work.left), max(work.left, work.right - WIDGET_WIDTH));
        int y = min(max(view->restore_window.top, work.top), max(work.top, work.bottom - WIDGET_HEIGHT));
        view->compact = 1;
        if (!pin_widget(window, x, y)) {
            view->compact = 0;
            const RECT large = view->restore_window;
            SetWindowPos(window, HWND_NOTOPMOST, large.left, large.top,
                         large.right - large.left, large.bottom - large.top, SWP_NOACTIVATE);
            if (view->restore_maximized)
                ShowWindow(window, SW_MAXIMIZE);
        }
    }
    InvalidateRect(window, NULL, FALSE);
}

static void checkpoint_window(HWND window, struct view *view, int close_after_save)
{
    if (view->boot_mode && view->qpc_frequency && !advance_qpc(view)) {
        view->failed = 1;
        DestroyWindow(window);
        return;
    }
    view->save_status = view->boot_mode ? checkpoint_boot_program(view) : save_card(view);
    if (close_after_save && !view->save_status)
        DestroyWindow(window);
    else
        InvalidateRect(window, NULL, FALSE);
}

static LRESULT CALLBACK window_proc(HWND window, UINT message, WPARAM wp, LPARAM lp)
{
    struct view *view = (void *)GetWindowLongPtrW(window, GWLP_USERDATA);
    switch (message) {
    case WM_NCCREATE:
        SetWindowLongPtrW(window, GWLP_USERDATA, (LONG_PTR)((CREATESTRUCTW *)lp)->lpCreateParams);
        break;
    case WM_GETMINMAXINFO: {
        MINMAXINFO *info = (MINMAXINFO *)lp;
        info->ptMinTrackSize.x = view && view->compact ? 192 : 310;
        info->ptMinTrackSize.y = view && view->compact ? 166 : 180;
        return 0;
    }
    case WM_KEYDOWN:
    case WM_KEYUP:
        if (wp == VK_F7 && message == WM_KEYDOWN && !(lp & (1L << 30))) {
            toggle_widget(window, view);
            return 0;
        }
        if (wp == VK_F6 && view->audio_enabled && message == WM_KEYDOWN && !(lp & (1L << 30))) {
            if (view->qpc_frequency && !advance_qpc(view)) {
                view->failed = 1;
                DestroyWindow(window);
                return 0;
            }
            view->audio_muted = !view->audio_muted;
            InvalidateRect(window, NULL, FALSE);
            return 0;
        }
        if ((wp == VK_F5 || wp == VK_F8) && view->card && (!view->boot_mode || view->boot_write) &&
            message == WM_KEYDOWN && !(lp & (1L << 30))) {
            checkpoint_window(window, view, wp == VK_F8);
            return 0;
        }
        for (unsigned i = 0; i < sizeof keys / sizeof *keys; ++i) {
            if (wp == keys[i]) {
                if (view->qpc_frequency && !advance_qpc(view)) {
                    view->failed = 1;
                    DestroyWindow(window);
                    return 0;
                }
                if (message == WM_KEYDOWN)
                    view->keys |= 1u << i;
                else
                    view->keys &= ~(1u << i);
                return 0;
            }
        }
        break;
    case WM_KILLFOCUS:
        if (view->qpc_frequency && !view->failed && !advance_qpc(view))
            view->failed = 1;
        view->keys = 0;
        return 0;
    case WM_TIMER:
        if (!advance_qpc(view)) {
            view->failed = 1;
            DestroyWindow(window);
        } else {
            InvalidateRect(window, NULL, FALSE);
        }
        return 0;
    case WM_ERASEBKGND:
        return 1;
    case WM_PRINTCLIENT: {
        RECT client;
        GetClientRect(window, &client);
        render((HDC)wp, &client, view);
        return 0;
    }
    case WM_PAINT: {
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(window, &paint);
        SendMessageW(window, WM_PRINTCLIENT, (WPARAM)dc, PRF_CLIENT);
        EndPaint(window, &paint);
        return 0;
    }
    case WM_CLOSE:
        if (view && view->save_on_close) {
            checkpoint_window(window, view, 1);
            return 0;
        }
        break;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(window, message, wp, lp);
}

static int save_bitmap(const wchar_t *path, const BITMAPINFOHEADER *info, const uint32_t *pixels)
{
    FILE *file = _wfopen(path, L"wb");
    if (!file)
        return 0;
    BITMAPFILEHEADER header = {.bfType = 0x4d42, .bfOffBits = sizeof header + sizeof *info};
    const size_t pixels_size = (size_t)info->biWidth * (size_t)-info->biHeight * sizeof *pixels;
    header.bfSize = header.bfOffBits + (DWORD)pixels_size;
    int written = fwrite(&header, sizeof header, 1, file) == 1 &&
                  fwrite(info, sizeof *info, 1, file) == 1 &&
                  fwrite(pixels, pixels_size, 1, file) == 1;
    return fclose(file) == 0 && written;
}

static int check_capture(HWND window, unsigned pressed, const wchar_t *capture)
{
    const struct view *view = (const void *)GetWindowLongPtrW(window, GWLP_USERDATA);
    RECT client;
    if (!GetClientRect(window, &client))
        return 0;
    const int width = client.right;
    const int height = client.bottom;
    const struct lcd_layout screen = layout(width, height, view->compact);
    BITMAPINFO info = {.bmiHeader = {
        .biSize = sizeof(BITMAPINFOHEADER), .biWidth = width, .biHeight = -height,
        .biPlanes = 1, .biBitCount = 32, .biCompression = BI_RGB
    }};
    HDC dc = CreateCompatibleDC(NULL);
    if (!dc)
        return 0;
    void *storage = NULL;
    HBITMAP bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &storage, NULL, 0);
    if (!bitmap) {
        DeleteDC(dc);
        return 0;
    }
    HGDIOBJ previous = SelectObject(dc, bitmap);
    SendMessageW(window, WM_PRINTCLIENT, (WPARAM)dc, PRF_CLIENT);
    GdiFlush();

    int passed = 1;
    /* Check every rendered pixel of the LCD against independently defined lamp geometry. */
    for (int y = 0; passed && y < LCD_H * screen.scale; ++y) {
        for (int x = 0; x < LCD_W * screen.scale; ++x) {
            int guest_x = x / screen.scale;
            int guest_y = y / screen.scale;
            int group = guest_y >= 18;
            int col = guest_x / 8 - 1;
            int row = guest_y - (group ? 18 : 9);
            int inner = guest_x % 8;
            int dark = 0;
            if (view->boot_mode)
                dark = guest_y == 0 && guest_x < 8 && (pressed & (0x80u >> guest_x));
            else if (col >= 0 && col < 4 && row >= 0 && row < 5 && inner > 0 && inner < 7)
                dark = row == 0 || row == 4 || inner == 1 || inner == 6 ||
                    (pressed & (1u << (group * 4 + col)));
            COLORREF expected = dark ? lit : unlit;
            uint32_t bgr = (GetRValue(expected) << 16) | (GetGValue(expected) << 8) | GetBValue(expected);
            uint32_t actual = ((const uint32_t *)storage)[(screen.y + y) * width + screen.x + x];
            if ((actual & 0xffffff) != bgr) {
                fprintf(stderr, "LCD mismatch at guest pixel %d,%d for buttons %02x\n", guest_x, guest_y, pressed);
                passed = 0;
                break;
            }
        }
    }
    if (passed && capture)
        passed = save_bitmap(capture, &info.bmiHeader, storage);
    SelectObject(dc, previous);
    DeleteObject(bitmap);
    DeleteDC(dc);
    return passed;
}

static int test_window(HWND window, struct view *view, const wchar_t *capture)
{
    uint64_t tick = 2 * HOST_VMU_QUANTUM_NS;
    if (!advance_lcd(view, tick) || !check_capture(window, 0, NULL))
        return 0;
    for (unsigned i = 0; i < sizeof keys / sizeof *keys; ++i) {
        SendMessageW(window, WM_KEYDOWN, keys[i], 0);
        tick += 2 * HOST_VMU_QUANTUM_NS;
        if (!advance_lcd(view, tick) || !check_capture(window, 1u << i, NULL))
            return 0;
        SendMessageW(window, WM_KEYUP, keys[i], 0);
        tick += 2 * HOST_VMU_QUANTUM_NS;
        if (!advance_lcd(view, tick) || !check_capture(window, 0, NULL))
            return 0;
    }
    SendMessageW(window, WM_KEYDOWN, VK_LEFT, 0);
    SendMessageW(window, WM_KEYDOWN, 'Z', 0);
    tick += 2 * HOST_VMU_QUANTUM_NS;
    if (!advance_lcd(view, tick) || !check_capture(window, 0x14, capture))
        return 0;
    if (!SetWindowPos(window, NULL, 0, 0, 366, 300, SWP_NOMOVE | SWP_NOZORDER) ||
        !check_capture(window, 0x14, NULL))
        return 0;
    SendMessageW(window, WM_KILLFOCUS, 0, 0);
    return advance_lcd(view, tick + 2 * HOST_VMU_QUANTUM_NS) && check_capture(window, 0, NULL);
}

static int test_widget(HWND window, struct view *view, const wchar_t *capture)
{
    RECT original, compact, restored;
    const uint64_t tick = HOST_VMU_QUANTUM_NS;
    if (!GetWindowRect(window, &original) || !advance_lcd(view, tick))
        return 0;
    SendMessageW(window, WM_KEYDOWN, VK_F7, 0);
    SendMessageW(window, WM_KEYDOWN, VK_F7, 1L << 30);
    if (!view->compact || !(GetWindowLongPtrW(window, GWL_EXSTYLE) & WS_EX_TOPMOST) ||
        !GetWindowRect(window, &compact) || compact.right - compact.left != WIDGET_WIDTH ||
        compact.bottom - compact.top != WIDGET_HEIGHT || !check_capture(window, 0, NULL))
        return 0;
    SendMessageW(window, WM_KEYDOWN, 'Z', 0);
    if (!advance_lcd(view, 3 * tick) || !check_capture(window, 0x10, capture))
        return 0;
    SendMessageW(window, WM_KEYDOWN, VK_F7, 0);
    if (view->compact || (GetWindowLongPtrW(window, GWL_EXSTYLE) & WS_EX_TOPMOST) ||
        !GetWindowRect(window, &restored) || !EqualRect(&original, &restored) ||
        !check_capture(window, 0x10, NULL))
        return 0;
    SendMessageW(window, WM_KILLFOCUS, 0, 0);
    return advance_lcd(view, 5 * tick) && check_capture(window, 0, NULL);
}

static int test_qpc(HWND window, struct view *view)
{
    if (!start_qpc(view))
        return 0;
    Sleep(20);
    SendMessageW(window, WM_TIMER, 1, 0);
    return !view->failed && view->clock.completed_quanta > 0 &&
           view->clock.completed_quanta <= HOST_VMU_MAX_QUANTA && check_capture(window, 0, NULL);
}

static int test_window_boot(HWND window, struct view *view, const wchar_t *capture)
{
    const uint64_t tick = HOST_VMU_QUANTUM_NS;
    if (strcmp(view->boot_program.name, "BOOT-LAMP") || view->boot_program.blocks != 3 ||
        !advance_lcd(view, tick) || !check_capture(window, 0, NULL))
        return 0;
    SendMessageW(window, WM_KEYDOWN, 'Z', 0);
    if (!advance_lcd(view, 2 * tick) || !check_capture(window, 0x10, capture))
        return 0;
    /* Save shortcuts are inert in a read-only boot session. */
    const EvmuPc pc = EvmuCpu_pc(view->device->pCpu);
    SendMessageW(window, WM_KEYDOWN, VK_F5, 0);
    SendMessageW(window, WM_KEYDOWN, VK_F8, 0);
    if (!IsWindow(window) || EvmuCpu_pc(view->device->pCpu) != pc || view->save_status)
        return 0;
    SendMessageW(window, WM_KEYUP, 'Z', 0);
    return advance_lcd(view, 3 * tick) && check_capture(window, 0, NULL) && test_qpc(window, view);
}

static int test_save_return(HWND window, struct view *view, const wchar_t *directory, const wchar_t *capture)
{
    toggle_widget(window, view);
    if (!view->compact)
        return HOST_VMU_FLASH_ERROR;
    wchar_t path[8192];
    const int length = swprintf(path, ARRAYSIZE(path), L"%ls\\VMU_A1.VMU", directory);
    if (length < 0 || (size_t)length >= ARRAYSIZE(path))
        return JP_VMU_ARGUMENT;
    HANDLE reader = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (reader == INVALID_HANDLE_VALUE)
        return JP_VMU_IO;
    SendMessageW(window, WM_KEYDOWN, VK_F8, 0);
    const int blocked = IsWindow(window) && view->save_status == JP_VMU_IO && !view->boot_saved &&
                        check_capture(window, 0x35, capture);
    if (!CloseHandle(reader) || !blocked)
        return HOST_VMU_FLASH_ERROR;
    SendMessageW(window, WM_KEYDOWN, VK_F8, 0);
    if (IsWindow(window) || view->save_status || !view->boot_saved)
        return HOST_VMU_FLASH_ERROR;
    puts("F8 retained the window on a blocked save; retry committed the guest page and closed.");
    return 0;
}

static int test_window_boot_save(HWND window, struct view *view, const wchar_t *capture,
                                 const wchar_t *return_test_directory)
{
    const uint64_t tick = HOST_VMU_QUANTUM_NS;
    if (strcmp(view->boot_program.name, "SAVE-LAMP") || view->boot_program.blocks != 3 ||
        !advance_lcd(view, tick) || !check_capture(window, 0, NULL))
        return HOST_VMU_FLASH_ERROR;
    SendMessageW(window, WM_KEYDOWN, 'Z', 0);
    if (!advance_lcd(view, 8 * tick) || !check_capture(window, 0x35, NULL))
        return HOST_VMU_FLASH_ERROR;
    SendMessageW(window, WM_KEYUP, 'Z', 0);
    if (!advance_lcd(view, 9 * tick))
        return HOST_VMU_FLASH_ERROR;
    if (!capture) {
        puts("Guest LCD showed the new save before closing without F5.");
        return 0;
    }
    if (return_test_directory)
        return test_save_return(window, view, return_test_directory, capture);

    SendMessageW(window, WM_KEYDOWN, VK_F5, 0);
    if (view->save_status)
        return view->save_status;
    if (!view->boot_saved || !check_capture(window, 0x35, capture))
        return HOST_VMU_FLASH_ERROR;

    /* Inject a change to a reserved byte outside the executable, then retry
     * after restoring it. The storage guard must reject the entire first save. */
    EvmuFlash *flash = view->device->pFlash;
    const EvmuAddress outside = EVMU_FLASH_SIZE - 1;
    const uint8_t original = EvmuFlash_readByte(flash, outside);
    if (!GBL_RESULT_SUCCESS(EvmuFlash_writeByte(flash, outside, original ^ 0x80)))
        return HOST_VMU_FLASH_ERROR;
    SendMessageW(window, WM_KEYDOWN, VK_F5, 0);
    const int rejected = view->save_status == JP_VMU_FORMAT;
    if (!GBL_RESULT_SUCCESS(EvmuFlash_writeByte(flash, outside, original)) || !rejected)
        return HOST_VMU_FLASH_ERROR;
    SendMessageW(window, WM_KEYDOWN, VK_F5, 0);
    if (view->save_status)
        return view->save_status;
    puts("Guest page saved; unrelated flash change rejected; restored card checkpointed.");
    return 0;
}

static int test_window_audio(HWND window, struct view *view, const wchar_t *capture)
{
    const uint64_t block = 2 * HOST_VMU_QUANTUM_NS;
    if (view->audio_status || !advance_lcd(view, block))
        return 0;
    SendMessageW(window, WM_KEYDOWN, 'Z', 0);
    if (!advance_lcd(view, 2 * block))
        return 0;
    SendMessageW(window, WM_KEYDOWN, VK_F5, 0);
    SendMessageW(window, WM_KEYDOWN, VK_F6, 0);
    if (!advance_lcd(view, 3 * block) || !view->audio_muted || view->save_status || view->saved_keys != 0x10)
        return 0;
    SendMessageW(window, WM_KEYDOWN, VK_F6, 0);
    if (!advance_lcd(view, 4 * block) || view->audio_muted || !check_capture(window, 0x10, capture))
        return 0;
    SendMessageW(window, WM_KEYUP, 'Z', 0);
    SendMessageW(window, WM_KEYDOWN, 'X', 0);
    if (!advance_lcd(view, 5 * block) || !check_capture(window, 0x20, NULL))
        return 0;
    SendMessageW(window, WM_KEYUP, 'X', 0);
    if (!advance_lcd(view, 6 * block) || !check_capture(window, 0, NULL))
        return 0;
    const uint64_t frames = 12 * SOUND_FRAMES;
    struct jp_audio_info info;
    if (view->audio_status || jp_audio_drain(SOUND_TIMEOUT_MS) != JP_AUDIO_OK ||
        jp_audio_snapshot(&info) != JP_AUDIO_OK || info.submitted != frames || info.consumed != frames ||
        !info.events || !info.session_muted || info.queued_frames || info.discarded ||
        info.clipped_samples || !info.clock_position)
        return 0;
    printf("VMU window consumed=%" PRIu64 " hash=%016" PRIx64 " hardware_muted=%u\n",
           info.consumed, info.source_hash, (unsigned)info.session_muted);
    return 1;
}

static int seed_card(void)
{
    enum { CARD_BYTES = JP_VMU_BLOCK_BYTES * JP_VMU_BLOCKS };
    uint8_t *blank = calloc(1, CARD_BYTES);
    uint8_t *image = calloc(1, CARD_BYTES);
    int status = JP_VMU_ALLOCATION;
    if (blank && image) {
        memcpy(image, card_id, sizeof card_id);
        memcpy(image + GUEST_START, guest_program, sizeof guest_program);
        memcpy(image + GUEST_START + sizeof guest_program, guest_loop, sizeof guest_loop);
        status = jp_vmu_store_create(0);
        if (!status)
            status = jp_vmu_store_open(0);
        if (!status) {
            status = jp_vmu_checkpoint_commit(0, blank, image, CARD_BYTES);
            jp_vmu_store_close(0);
        }
    }
    free(blank);
    free(image);
    return status;
}

int wmain(int argc, wchar_t **argv)
{
    const int card_cmd = argc >= 3 && wcscmp(argv[1], L"--card") == 0;
    const int boot_cmd = argc >= 3 && wcscmp(argv[1], L"--boot-card") == 0;
    const int writable_cmd = argc >= 3 && wcscmp(argv[1], L"--boot-card-write") == 0;
    const int standalone = argc > 1 &&
                           (!wcscmp(argv[1], L"--sound") || !wcscmp(argv[1], L"--widget"));
    const int positional = card_cmd || boot_cmd || writable_cmd ? 3 : standalone ? 1 : argc;
    int sound = 0;
    int widget = 0;
    int save_on_close = 0;
    while (argc > positional) {
        const wchar_t *option = argv[argc - 1];
        if (!sound && wcscmp(option, L"--sound") == 0)
            sound = 1;
        else if (!widget && wcscmp(option, L"--widget") == 0)
            widget = 1;
        else if (writable_cmd && !save_on_close && wcscmp(option, L"--save-on-close") == 0)
            save_on_close = 1;
        else
            break;
        --argc;
    }
    const int test = argc == 3 && wcscmp(argv[1], L"--self-test") == 0;
    const int widget_test = argc == 3 && wcscmp(argv[1], L"--widget-test") == 0;
    const int seed = argc == 3 && wcscmp(argv[1], L"--seed-card") == 0;
    const int card_mode = argc == 3 && card_cmd;
    const int card_test = (argc == 3 || argc == 4) && wcscmp(argv[1], L"--card-test") == 0;
    const int audio_test = argc == 5 && wcscmp(argv[1], L"--card-audio-test") == 0;
    const int inspect = argc == 3 && wcscmp(argv[1], L"--inspect-card") == 0;
    const int boot = argc == 3 && boot_cmd;
    const int boot_test = argc == 4 && wcscmp(argv[1], L"--boot-window-test") == 0;
    const int boot_write = argc == 3 && writable_cmd;
    const int boot_save_test = argc == 4 && wcscmp(argv[1], L"--boot-save-test") == 0;
    const int boot_return_test = argc == 4 && wcscmp(argv[1], L"--boot-return-test") == 0;
    const int boot_discard_test = argc == 3 && wcscmp(argv[1], L"--boot-discard-test") == 0;
    const int boot_mode = boot || boot_test || boot_write || boot_save_test || boot_return_test || boot_discard_test;
    const int use_store = seed || card_mode || card_test || inspect || audio_test || boot_mode;
    if (argc != 1 && !test && !widget_test && !use_store)
        return 2;

    int status = 0;
    if (use_store) {
        status = jp_vmu_store_initialize(argv[2]);
        if (status)
            return status;
    }
    struct view view = {.audio_enabled = sound || audio_test, .boot_mode = boot_mode,
                        .boot_write = boot_write || boot_save_test || boot_return_test || boot_discard_test,
                        .save_on_close = save_on_close};
    if (seed) {
        status = seed_card();
        goto done;
    }

    status = 1;
    view.device = GBL_OBJECT_NEW(EvmuDevice);
    if (!view.device)
        goto done;
    if (use_store) {
        status = host_vmu_card_attach(view.device->pFlash, 0, &view.card);
        if (status)
            goto done;
        if (view.boot_mode) {
            status = host_vmu_boot_from_card(view.device, &view.boot_program);
            if (status)
                goto done;
        } else {
            if (!configure_card(&view)) {
                status = JP_VMU_FORMAT;
                goto done;
            }
            printf("Loaded buttons: %02X\n", (unsigned)view.saved_keys);
            if (inspect)
                goto done;
        }
    } else {
        size_t bytes = sizeof guest_program;
        if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(view.device->pFlash, GUEST_START, guest_program, &bytes)) ||
            bytes != sizeof guest_program)
            goto done;
        bytes = sizeof guest_loop;
        if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(view.device->pFlash, GUEST_START + sizeof guest_program,
                                                    guest_loop, &bytes)) || bytes != sizeof guest_loop)
            goto done;
        if (view.audio_enabled && !install_diagnostic_rom(view.device->pRom))
            goto done;
    }

    status = 1;
    if (!view.boot_mode && !begin_lcd_program(&view))
        goto done;
    const wchar_t name[] = L"HostVmuLcdDiagnostic";
    HINSTANCE instance = GetModuleHandleW(NULL);
    const WNDCLASSW window_class = {.lpfnWndProc = window_proc, .hInstance = instance,
        .hCursor = LoadCursorW(NULL, MAKEINTRESOURCEW(32512)), .lpszClassName = name};
    if (!RegisterClassW(&window_class))
        goto done;
    const wchar_t *title = view.boot_mode ? L"VMU card program" :
                            view.card ? L"VMU diagnostic card" : L"VMU LCD and button test";
    wchar_t program_name[32], program_title[64];
    if (view.boot_mode && MultiByteToWideChar(932, MB_ERR_INVALID_CHARS, view.boot_program.name,
                                             -1, program_name, 32) > 1) {
        swprintf(program_title, 64, L"VMU card program — %ls", program_name);
        title = program_title;
    }
    HWND window = CreateWindowExW(0, name, title, WS_OVERLAPPEDWINDOW,
        CW_USEDEFAULT, CW_USEDEFAULT, 440, 398, NULL, NULL, instance, &view);
    if (!window)
        goto done;

    if (widget_test) {
        if (test_widget(window, &view, argv[2])) {
            puts("Compact topmost LCD, repeat suppression, restored size and pixel/input continuity verified.");
            status = 0;
        }
    } else if (boot_test) {
        if (test_window_boot(window, &view, argv[3])) {
            puts("Card program LCD, Windows key messages, QPC, and read-only shortcut verified.");
            status = 0;
        }
    } else if (boot_save_test || boot_return_test || boot_discard_test) {
        status = test_window_boot_save(window, &view, boot_discard_test ? NULL : argv[3],
                                       boot_return_test ? argv[2] : NULL);
    } else if (audio_test) {
        view.audio_capture = _wfopen(argv[3], L"wb");
        if (view.audio_capture) {
            start_audio(&view, 1);
            status = !test_window_audio(window, &view, argv[4]);
        }
    } else if (test) {
        if (test_window(window, &view, argv[2]) && test_qpc(window, &view)) {
            puts("20 LCD frames verified: 8 key presses and releases, paired input, resize, and focus clear.");
            puts("Windows QPC timer advanced the guest and painted the expected LCD pixels.");
            status = 0;
        }
    } else if (card_test) {
        SendMessageW(window, WM_KEYDOWN, VK_LEFT, 0);
        SendMessageW(window, WM_KEYDOWN, 'Z', 0);
        SendMessageW(window, WM_KEYDOWN, VK_F5, 0);
        status = view.save_status;
        if (!status && (view.saved_keys != 0x14 || !advance_lcd(&view, 2 * HOST_VMU_QUANTUM_NS) ||
                        !check_capture(window, 0x14, argc == 4 ? argv[3] : NULL)))
            status = HOST_VMU_FLASH_ERROR;
    } else {
        if (view.audio_enabled)
            start_audio(&view, 0);
        if (start_qpc(&view) && SetTimer(window, 1, 16, NULL)) {
            if (widget)
                toggle_widget(window, &view);
            ShowWindow(window, SW_SHOWNORMAL);
            MSG message;
            int result;
            while ((result = GetMessageW(&message, NULL, 0, 0)) > 0) {
                TranslateMessage(&message);
                DispatchMessageW(&message);
            }
            status = view.failed || result < 0;
        }
    }
    if (IsWindow(window))
        DestroyWindow(window);

done:
    if (view.audio_capture && fclose(view.audio_capture) && !status)
        status = 1;
    if (view.audio_owner && jp_audio_close(SOUND_TIMEOUT_MS) != JP_AUDIO_OK && !status)
        status = 1;
    if (view.card) {
        const int close_status = host_vmu_card_detach(view.card);
        if (!status)
            status = close_status;
    }
    if (view.device)
        GBL_UNREF(view.device);
    if (use_store) {
        const int shutdown_status = jp_vmu_store_shutdown();
        if (!status)
            status = shutdown_status;
    }
    if (status && use_store)
        fprintf(stderr, "VMU diagnostic card status %d\n", status);
    return status;
}
