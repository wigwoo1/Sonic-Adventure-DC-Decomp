#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

#include "jp_native_vmu_handoff_internal.h"

/* SDK calls use signed 32-bit drive and status values. This TU uses Win32
 * declarations and is built apart from the Dreamcast headers. */
extern int32_t buStat(int32_t drive);
extern int32_t buGetLastError(int32_t drive);
extern int32_t buIsReady(int32_t drive);
extern int32_t vmsfs_c_getstate(int32_t drive);
extern void buExecServer(void);

enum { CARD = 0, PATH_CAPACITY = 8192, COMMAND_CAPACITY = 2 * PATH_CAPACITY + 128 };
enum return_request { RETURN_NONE, RETURN_PENDING, RETURN_POSTED };
static wchar_t card_root[PATH_CAPACITY];
static HANDLE child;
static DWORD child_thread;
static enum return_request return_requested;
static struct jp_vmu_handoff_info state;
static wchar_t pending_window[PATH_CAPACITY];
static uint32_t pending_flags;
static void *command_fiber;
static int command_completed;

static int owner(void)
{
    struct jp_vmu_store_info info;
    if (!card_root[0])
        return JP_VMU_NOT_INITIALIZED;
    return jp_vmu_store_snapshot(&info);
}

int jp_vmu_handoff_initialize(const wchar_t *directory)
{
    if (!directory || !*directory)
        return JP_VMU_ARGUMENT;
    if (card_root[0])
        return JP_VMU_STATE;
    wchar_t full[PATH_CAPACITY];
    const DWORD length = GetFullPathNameW(directory, PATH_CAPACITY, full, NULL);
    if (length == 0 || length >= PATH_CAPACITY || wcschr(full, L'"'))
        return JP_VMU_ARGUMENT;
    const int status = jp_vmu_store_initialize(full);
    if (!status) {
        wmemcpy(card_root, full, length + 1);
        state = (struct jp_vmu_handoff_info){0};
    }
    return status;
}

/* The absolute paths have already been checked for quotes. Double terminal
 * backslashes so the Windows CRT retains them in the quoted argument. */
static wchar_t *append_path(wchar_t *out, const wchar_t *path)
{
    const size_t length = wcslen(path);
    *out++ = L'"';
    wmemcpy(out, path, length);
    out += length;
    for (size_t i = length; i && path[i - 1] == L'\\'; --i)
        *out++ = L'\\';
    *out++ = L'"';
    *out = L'\0';
    return out;
}

static int in_flight(void)
{
    return state.phase == JP_HANDOFF_WINDOW || state.phase == JP_HANDOFF_RECLAIM ||
           state.phase == JP_HANDOFF_MOUNT || state.phase == JP_HANDOFF_EXPORTING ||
           state.phase == JP_HANDOFF_READING;
}

static BOOL CALLBACK close_child_window(HWND window, LPARAM result)
{
    DWORD pid;
    wchar_t name[32];
    if (!GetWindowThreadProcessId(window, &pid) || pid != state.pid ||
        !GetClassNameW(window, name, ARRAYSIZE(name)) || wcscmp(name, L"HostVmuLcdDiagnostic"))
        return TRUE;
    *(int *)result = PostMessageW(window, WM_CLOSE, 0, 0) ? 1 : -1;
    return FALSE;
}

int jp_vmu_handoff_request_return(void)
{
    const int access = owner();
    if (access)
        return access;
    if (state.phase != JP_HANDOFF_WINDOW)
        return JP_VMU_STATE;
    if (return_requested == RETURN_NONE)
        return_requested = RETURN_PENDING;
    return JP_VMU_OK;
}

static int normalize_window(const wchar_t *window_exe, uint32_t flags, wchar_t *path)
{
    const uint32_t supported = JP_HANDOFF_WRITE | JP_HANDOFF_AUDIO | JP_HANDOFF_HIDDEN | JP_HANDOFF_WIDGET;
    if (!window_exe || !*window_exe || flags & ~supported)
        return 0;
    const DWORD length = GetFullPathNameW(window_exe, PATH_CAPACITY, path, NULL);
    return length && length < PATH_CAPACITY && !wcschr(path, L'"') &&
           2 * ((size_t)length + wcslen(card_root)) + 64 < COMMAND_CAPACITY;
}

int jp_vmu_handoff_prepare_export(const wchar_t *window_exe, uint32_t flags)
{
    const int access = owner();
    if (access)
        return access;
    if (in_flight() || vmsfs_c_getstate(CARD))
        return JP_VMU_BUSY;
    if (!normalize_window(window_exe, flags, pending_window))
        return JP_VMU_ARGUMENT;
    pending_flags = flags;
    command_fiber = IsThreadAFiber() ? GetCurrentFiber() : NULL;
    command_completed = 0;
    state = (struct jp_vmu_handoff_info){.phase = JP_HANDOFF_EXPORTING};
    return JP_VMU_OK;
}

void jp_vmu_handoff_export_result(int32_t status)
{
    if (state.phase == JP_HANDOFF_EXPORTING) {
        state.filesystem_status = status;
        command_completed = 1;
    }
}

int jp_vmu_handoff_prepare_readback(void)
{
    const int access = owner();
    if (access)
        return access;
    if (in_flight() || vmsfs_c_getstate(CARD))
        return JP_VMU_BUSY;
    if (state.phase != JP_HANDOFF_READY && state.phase != JP_HANDOFF_READ_READY &&
        state.phase != JP_HANDOFF_READ_FAILED)
        return JP_VMU_STATE;
    if (!state.pid || state.child_exit || state.launch_error || !buIsReady(CARD))
        return JP_VMU_STATE;
    command_fiber = IsThreadAFiber() ? GetCurrentFiber() : NULL;
    command_completed = 0;
    state.phase = JP_HANDOFF_READING;
    state.storage_status = 0;
    state.filesystem_status = 0;
    return JP_VMU_OK;
}

void jp_vmu_handoff_readback_result(int32_t status)
{
    if (state.phase == JP_HANDOFF_READING) {
        state.filesystem_status = status;
        command_completed = 1;
    }
}

int jp_vmu_handoff_start(const wchar_t *window_exe, uint32_t flags)
{
    const int access = owner();
    if (access)
        return access;
    if (in_flight())
        return JP_VMU_BUSY;
    if (vmsfs_c_getstate(CARD))
        return JP_VMU_BUSY;
    if (!buIsReady(CARD) || buGetLastError(CARD))
        return JP_VMU_STATE;

    wchar_t executable[PATH_CAPACITY];
    if (!normalize_window(window_exe, flags, executable))
        return JP_VMU_ARGUMENT;
    wchar_t *command = HeapAlloc(GetProcessHeap(), 0, COMMAND_CAPACITY * sizeof *command);
    if (!command)
        return JP_VMU_ALLOCATION;
    wchar_t *tail = append_path(command, executable);
    const wchar_t *mode = flags & JP_HANDOFF_WRITE ? L" --boot-card-write " : L" --boot-card ";
    const size_t mode_length = wcslen(mode);
    wmemcpy(tail, mode, mode_length);
    tail = append_path(tail + mode_length, card_root);
    if (flags & JP_HANDOFF_AUDIO) {
        const size_t length = ARRAYSIZE(L" --sound");
        wmemcpy(tail, L" --sound", length);
        tail += length - 1;
    }
    if (flags & JP_HANDOFF_WIDGET)
        wmemcpy(tail, L" --widget", ARRAYSIZE(L" --widget"));

    const int close_status = jp_vmu_store_close(CARD);
    if (close_status) {
        HeapFree(GetProcessHeap(), 0, command);
        return close_status;
    }
    state = (struct jp_vmu_handoff_info){.phase = JP_HANDOFF_RECLAIM};
    buExecServer();

    STARTUPINFOW startup = {.cb = sizeof startup, .dwFlags = STARTF_USESHOWWINDOW,
                            .wShowWindow = flags & JP_HANDOFF_HIDDEN ? SW_HIDE : SW_SHOWNORMAL};
    PROCESS_INFORMATION process = {0};
    if (CreateProcessW(executable, command, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL,
                       &startup, &process)) {
        CloseHandle(process.hThread);
        child = process.hProcess;
        child_thread = process.dwThreadId;
        return_requested = RETURN_NONE;
        state.pid = process.dwProcessId;
        state.phase = JP_HANDOFF_WINDOW;
    } else {
        state.launch_error = GetLastError();
    }
    HeapFree(GetProcessHeap(), 0, command);
    return JP_VMU_OK;
}

int jp_vmu_handoff_poll(struct jp_vmu_handoff_info *out)
{
    const int access = owner();
    if (access)
        return access;
    if (!out)
        return JP_VMU_ARGUMENT;

    if (state.phase == JP_HANDOFF_EXPORTING || state.phase == JP_HANDOFF_READING) {
        const int exporting = state.phase == JP_HANDOFF_EXPORTING;
        if ((IsThreadAFiber() ? GetCurrentFiber() : NULL) != command_fiber)
            return JP_VMU_THREAD;
        if (!command_completed && buStat(CARD) == 0 && !command_completed) {
            /* No pending SDK command or matching completion remains. */
            state.storage_status = JP_VMU_STATE;
            state.phase = exporting ? JP_HANDOFF_EXPORT_FAILED : JP_HANDOFF_READ_FAILED;
        } else if (command_completed && exporting) {
            state.phase = JP_HANDOFF_EXPORT_FAILED;
            if (!state.filesystem_status)
                state.storage_status = jp_vmu_handoff_start(pending_window, pending_flags);
        } else if (command_completed) {
            state.phase = state.filesystem_status ? JP_HANDOFF_READ_FAILED : JP_HANDOFF_READ_READY;
        }
    }
    if (state.phase == JP_HANDOFF_WINDOW) {
        const DWORD wait = WaitForSingleObject(child, 0);
        if (wait == WAIT_FAILED)
            return JP_VMU_IO;
        if (wait == WAIT_OBJECT_0) {
            DWORD exit_code;
            if (!GetExitCodeProcess(child, &exit_code))
                return JP_VMU_IO;
            state.child_exit = exit_code;
            CloseHandle(child);
            child = NULL;
            child_thread = 0;
            return_requested = RETURN_NONE;
            state.phase = JP_HANDOFF_RECLAIM;
        } else if (return_requested == RETURN_PENDING) {
            int posted = 0;
            EnumThreadWindows(child_thread, close_child_window, (LPARAM)&posted);
            if (posted < 0)
                return JP_VMU_IO;
            if (posted)
                return_requested = RETURN_POSTED;
        }
    }
    if (state.phase == JP_HANDOFF_RECLAIM) {
        jp_vmu_store_clear_error();
        state.storage_status = jp_vmu_store_open(CARD);
        if (!state.storage_status) {
            state.phase = JP_HANDOFF_MOUNT;
            buExecServer();
        }
    }
    if (state.phase == JP_HANDOFF_MOUNT && buStat(CARD) == 0) {
        state.filesystem_status = buGetLastError(CARD);
        state.phase = state.filesystem_status || !buIsReady(CARD) ? JP_HANDOFF_MOUNT_FAILED : JP_HANDOFF_READY;
    }
    *out = state;
    return JP_VMU_OK;
}

int jp_vmu_handoff_shutdown(void)
{
    const int access = owner();
    if (access)
        return access;
    if (in_flight())
        return JP_VMU_BUSY;
    const int status = jp_vmu_store_shutdown();
    if (!status) {
        card_root[0] = L'\0';
        state = (struct jp_vmu_handoff_info){0};
    }
    return status;
}
