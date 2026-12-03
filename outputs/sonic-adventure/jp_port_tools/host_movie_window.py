"""Own one native movie window across multiple decoded clips."""

import ctypes as C

from host_preview_build import preview_libraries
from native_gpu_test_support import GPU, Failure, I, P, S, U
from native_packet_test_support import bind


class MovieWindow:
    @classmethod
    def borrow(cls, renderer, window, width, height):
        """Use the game device's renderer object without taking ownership."""
        if not window or width <= 0 or height <= 0:
            raise ValueError('Choose a live native renderer window and positive dimensions.')
        instance = cls.__new__(cls)
        instance.library = C.CDLL(str(renderer))
        instance.window = window if isinstance(window, P) else P(window)
        instance.width, instance.height = width, height
        instance.closed = False
        instance.borrowed = True
        instance._bind(instance.library)
        if not instance.pump(instance.window):
            raise ValueError('The borrowed game window is already closing.')
        return instance

    def _bind(self, library):
        self.pump = bind(library, 'jp_window_pump', I, P)
        self.upload = bind(library, 'jp_window_upload', I, P, P, S, P)
        self.present = bind(library, 'jp_window_present', I, P, U, P)
        self.readback = bind(library, 'jp_window_readback', I, P, P, S, P)

    def __init__(self, build, width, height):
        renderer, frames, _ = preview_libraries(build)
        self.frames_owner = C.CDLL(str(frames))
        self.gpu = GPU(renderer)
        self.window, failure = P(), Failure()
        self.width, self.height = width, height
        self.closed = False
        self.borrowed = False
        self.close_window = bind(self.gpu.lib, 'jp_window_close', None, P)
        self._bind(self.gpu.lib)
        open_window = bind(self.gpu.lib, 'jp_window_open', I, P, U, U, I, P, P)
        try:
            if open_window(self.gpu.handle, width, height, 1, C.byref(self.window), C.byref(failure)):
                raise RuntimeError('Could not open the native movie window.')
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self.closed:
            return
        if self.borrowed:
            self.closed = True
            return
        if self.window:
            self.close_window(self.window)
        self.gpu.close(self.gpu.handle)
        self.closed = True
