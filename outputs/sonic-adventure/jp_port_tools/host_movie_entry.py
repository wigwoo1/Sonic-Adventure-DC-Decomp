"""Bind local host opening playback to the native game's checked movie entry."""

import ctypes as C

from host_movie_window import MovieWindow
from host_opening_sequence import opening_sequence
from host_windows_input import WindowsInput


Provider = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_int))


class MovieInfo(C.Structure):
    _fields_ = [(n, C.c_uint64) for n in ('starts', 'completions', 'invocations', 'failures')]
    _fields_ += [(n, C.c_uint32) for n in ('owner_thread', 'bound', 'busy', 'status')]
    _fields_ += [(n, C.c_int32) for n in ('provider_error', 'last_result')]


class NativeMovieEntry:
    def __init__(self, manifest, build, window, upstream, assets, decoder, audio, fades, *, muted=False):
        self.library = C.CDLL(manifest['movie_DLL'])
        self.bind = self.library.jp_movie_bind
        self.bind.argtypes, self.bind.restype = [C.c_void_p, C.c_void_p], C.c_int
        self.checked = self.library.jp_movie_play_checked
        self.checked.argtypes, self.checked.restype = [C.c_int, C.POINTER(C.c_int)], C.c_int
        self.snapshot = self.library.jp_movie_snapshot
        self.snapshot.argtypes, self.snapshot.restype = [C.POINTER(MovieInfo)], C.c_int
        self.error = None
        self.playback = None

        @Provider
        def callback(_context, index, result):
            try:
                if index != 0:
                    raise ValueError('Host movie provider currently implements the opening list only.')
                with WindowsInput.borrow(manifest['frames_DLL'], first_connected=True) as pads, \
                        MovieWindow.borrow(manifest['GPU_DLL'], window, 640, 480) as display:
                    before = pads.info().polls
                    # Consume the pre-loop state; a held button is not a new press.
                    pads.next_pad()
                    self.playback = opening_sequence(upstream, assets, build, decoder, audio,
                                                     fades, muted=muted, display=display,
                                                     input_device=pads)
                    self.playback['input'] = dict(borrowed=True, polls_before=before,
                                                 polls_after=pads.info().polls,
                                                 last_port=pads.last_port)
                if not self.playback.get('opening_completed'):
                    raise RuntimeError('The opening window closed before playback completed.')
                result[0] = self.playback['opening_result']
                return 0
            except Exception as error:
                self.error = str(error)
                return 1

        self.callback = callback

    def __enter__(self):
        code = self.bind(C.cast(self.callback, C.c_void_p), None)
        if code:
            raise RuntimeError(f'Could not bind the host movie provider ({code}).')
        return self

    def __exit__(self, *args):
        code = self.bind(None, None)
        if code:
            raise RuntimeError(f'Could not release the host movie provider ({code}).')

    def play(self, index):
        result = C.c_int(-2)
        code = self.checked(index, C.byref(result))
        if code:
            raise RuntimeError(f'Native movie entry failed ({code}): {self.error or "provider error"}')
        return result.value

    def info(self):
        result = MovieInfo()
        code = self.snapshot(C.byref(result))
        if code:
            raise RuntimeError(f'Could not read native movie state ({code}).')
        return {name: getattr(result, name) for name, _ in MovieInfo._fields_}
