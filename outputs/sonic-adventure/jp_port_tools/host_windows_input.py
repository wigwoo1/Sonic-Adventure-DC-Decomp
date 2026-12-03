"""Read the native controller records on the same thread as the simulation."""

import ctypes as C
from ctypes import wintypes as W

from native_packet_test_support import bind


I, P, U = C.c_int, C.c_void_p, C.c_uint32
KEYBOARD_AND_CONTROLLERS = 3
RENDERER_CLASS = 'SA_Native_Renderer_Research_Window'


class Sample(C.Structure):
    _fields_ = [('connected', U), ('buttons', U)]
    _fields_ += [(name, C.c_int32) for name in ('x1', 'y1', 'x2', 'y2')]
    _fields_ += [('left', U), ('right', U)]


class Peripheral(C.Structure):
    _fields_ = [(name, U) for name in ('id', 'support', 'on', 'off', 'press', 'release')]
    _fields_ += [('r', C.c_uint16), ('l', C.c_uint16)]
    _fields_ += [(name, C.c_int16) for name in ('x1', 'y1', 'x2', 'y2')]
    _fields_ += [('name', P), ('extend', P), ('old', U), ('info', P)]


class Info(C.Structure):
    _fields_ = [('polls', C.c_uint64)]
    _fields_ += [(name, U) for name in ('status', 'source_kind', 'focused', 'connected_mask',
                                       'xinput_available', 'os_error', 'record_bytes')]


Source = C.CFUNCTYPE(I, P, C.POINTER(Sample))


def preview_window_handle():
    """Resolve the preview's one renderer window on its owner thread."""
    user = C.WinDLL('user32', use_last_error=True)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    callback = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    enumerate_windows = bind(user, 'EnumThreadWindows', W.BOOL, W.DWORD, callback, W.LPARAM)
    class_name = bind(user, 'GetClassNameW', I, W.HWND, W.LPWSTR, I)
    thread_id = bind(kernel, 'GetCurrentThreadId', W.DWORD)
    matches = []

    @callback
    def collect(hwnd, _param):
        name = C.create_unicode_buffer(128)
        if class_name(hwnd, name, len(name)) and name.value == RENDERER_CLASS:
            matches.append(hwnd)
        return True

    if not enumerate_windows(thread_id(), collect, 0) or len(matches) != 1:
        raise RuntimeError('Could not identify the preview window for keyboard input')
    return matches[0]


class WindowsInput:
    @classmethod
    def borrow(cls, dll, *, first_connected=False):
        """Read an already-live owner; never initialize or shut it down."""
        instance = cls.__new__(cls)
        instance._connect(C.CDLL(str(dll)))
        instance.borrowed = True
        instance.first_connected = first_connected
        instance.info()  # ABI, owner-thread and initialized-state checks.
        return instance

    def _connect(self, library):
        self.library = library
        self.poll = bind(library, 'jp_input_poll', I)
        self.record = bind(library, 'jp_input_record', C.POINTER(Peripheral), U)
        self.snapshot = bind(library, 'jp_input_snapshot', I, C.POINTER(Info))
        if (bind(library, 'jp_input_record_size', C.c_size_t)() != C.sizeof(Peripheral) or
                bind(library, 'jp_input_info_size', C.c_size_t)() != C.sizeof(Info)):
            raise RuntimeError('The Windows input DLL has an incompatible controller record layout')

    def __init__(self, dll, window, source=None):
        library = C.CDLL(str(dll))
        self._connect(library)
        self.borrowed = False
        self.first_connected = False
        self.source = source
        self.shutdown = bind(library, 'jp_input_shutdown', I)
        initialize = bind(library, 'jp_input_initialize', I, P, U, P, P)
        flags = KEYBOARD_AND_CONTROLLERS if source is None else 0
        code = initialize(window, flags, C.cast(source, P) if source is not None else None, None)
        if code:
            raise RuntimeError(f'Could not start the Windows input provider ({code})')

    def __enter__(self):
        return self

    def __exit__(self, _kind, _error, _trace):
        if self.borrowed:
            return
        code = self.shutdown()
        if code:
            raise RuntimeError(f'Could not shut down the Windows input provider ({code})')

    def next_pad(self):
        code = self.poll()
        if code:
            raise RuntimeError(f'Windows input polling failed ({code})')
        slot = 0
        if self.first_connected:
            mask = self.info().connected_mask
            if not mask:
                self.last_port = None
                return Peripheral()
            slot = next(port for port in range(4) if mask & (1 << port))
        self.last_port = slot
        record = self.record(slot)
        if not record:
            raise RuntimeError('The Windows input provider did not return port A')
        return record.contents

    def info(self):
        result = Info()
        code = self.snapshot(C.byref(result))
        if code:
            raise RuntimeError(f'Could not query Windows input ({code})')
        return result
