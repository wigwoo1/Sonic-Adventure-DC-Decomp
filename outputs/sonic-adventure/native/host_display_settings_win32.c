#include "host_display_settings_win32.h"

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

#define SETTINGS_MAGIC UINT32_C(0x31534448) /* HDS1, little-endian Windows */
#define SETTINGS_WORDS 9
#define PATH_CAPACITY 32768

void host_display_settings_defaults(struct host_display_settings *settings)
{
    if (settings) {
        *settings = (struct host_display_settings){960, 720, 100, 60, 4, 3, 100, 0};
    }
}

static int valid(const struct host_display_settings *settings)
{
    if (!settings || !settings->output_width || settings->output_width > 8192 ||
        !settings->output_height || settings->output_height > 8192 ||
        !settings->render_percent || settings->render_percent > 100 ||
        (settings->fps != 60 && settings->fps != 120 && settings->fps != 240) ||
        settings->hd_textures > 1) {
        return 0;
    }

    const uint32_t aw = settings->aspect_width, ah = settings->aspect_height;
    if ((aw == 0) != (ah == 0) || aw > 8192 || ah > 8192 ||
        (uint64_t)settings->output_width * ah < aw ||
        (uint64_t)settings->output_height * aw < ah) {
        return 0;
    }

    const uint32_t texture = settings->texture_percent;
    return texture == 0 || texture == 25 || texture == 50 || texture == 75 || texture == 100;
}

int host_display_settings_read(const wchar_t *path, struct host_display_settings *settings)
{
    if (!path || !*path || !settings) {
        return HOST_DISPLAY_SETTINGS_ARGUMENT;
    }

    HANDLE file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
                             NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) {
        return GetLastError() == ERROR_FILE_NOT_FOUND ? HOST_DISPLAY_SETTINGS_MISSING :
                                                       HOST_DISPLAY_SETTINGS_IO;
    }

    /* Read at most one extra byte to reject suffixes or future formats. */
    uint32_t words[SETTINGS_WORDS + 1] = {0};
    DWORD read_bytes = 0;
    const BOOL read = ReadFile(file, words, SETTINGS_WORDS * sizeof(uint32_t) + 1, &read_bytes, NULL);
    const BOOL closed = CloseHandle(file);
    if (!read || !closed) {
        return HOST_DISPLAY_SETTINGS_IO;
    }
    if (read_bytes != SETTINGS_WORDS * sizeof(uint32_t) || words[0] != SETTINGS_MAGIC) {
        return HOST_DISPLAY_SETTINGS_FORMAT;
    }

    const struct host_display_settings decoded = {
        words[1], words[2], words[3], words[4], words[5], words[6], words[7], words[8],
    };
    if (!valid(&decoded)) {
        return HOST_DISPLAY_SETTINGS_FORMAT;
    }
    *settings = decoded;
    return HOST_DISPLAY_SETTINGS_OK;
}

int host_display_settings_write(const wchar_t *path, const struct host_display_settings *settings)
{
    if (!path || !*path || !valid(settings)) {
        return HOST_DISPLAY_SETTINGS_ARGUMENT;
    }

    wchar_t target[PATH_CAPACITY], temporary[PATH_CAPACITY];
    const DWORD length = GetFullPathNameW(path, PATH_CAPACITY, target, NULL);
    if (!length || length >= PATH_CAPACITY - 64) {
        return HOST_DISPLAY_SETTINGS_ARGUMENT;
    }

    static volatile LONG sequence;
    HANDLE file = INVALID_HANDLE_VALUE;
    for (unsigned attempt = 0; attempt < 16; ++attempt) {
        const int count = swprintf(temporary, PATH_CAPACITY, L"%ls.%08lX.%08lX.tmp", target,
                                   GetCurrentProcessId(), (unsigned long)InterlockedIncrement(&sequence));
        if (count < 0) {
            return HOST_DISPLAY_SETTINGS_ARGUMENT;
        }
        file = CreateFileW(temporary, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
        if (file != INVALID_HANDLE_VALUE) {
            break;
        }
        const DWORD error = GetLastError();
        if (error != ERROR_FILE_EXISTS && error != ERROR_ALREADY_EXISTS) {
            return HOST_DISPLAY_SETTINGS_IO;
        }
    }
    if (file == INVALID_HANDLE_VALUE) {
        return HOST_DISPLAY_SETTINGS_IO;
    }

    const uint32_t words[SETTINGS_WORDS] = {
        SETTINGS_MAGIC, settings->output_width, settings->output_height,
        settings->render_percent, settings->fps, settings->aspect_width, settings->aspect_height,
        settings->texture_percent, settings->hd_textures,
    };
    DWORD wrote = 0;
    const BOOL written = WriteFile(file, words, sizeof(words), &wrote, NULL) &&
        wrote == sizeof(words) && FlushFileBuffers(file);
    const BOOL closed = CloseHandle(file);
    if (written && closed && MoveFileExW(temporary, target, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        return HOST_DISPLAY_SETTINGS_OK;
    }
    DeleteFileW(temporary);
    return HOST_DISPLAY_SETTINGS_IO;
}
