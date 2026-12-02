"""Opt-in GPU texture reuse in the Windows display coordinator."""

import ctypes as C

from host_display_runtime import DisplayRuntime, I, P, Q, S, U
from native_packet_test_support import bind


class CacheStats(C.Structure):
    _fields_ = [('hits', Q), ('misses', Q), ('payload_bytes', S), ('entries', U)]


class CachedDisplayRuntime(DisplayRuntime):
    """Own the cache configuration for a single renderer device and window thread."""

    def __init__(self, window, renderer, frames, store, simulation_hz, catalog=None, *, cache_budget):
        if cache_budget <= 0 or cache_budget > S(-1).value:
            raise ValueError('The texture cache budget must be a positive native size')
        library = C.CDLL(str(renderer))
        self.configure_cache = bind(library, 'jp_window_set_texture_cache', I, P, S)
        self.read_cache_stats = bind(library, 'jp_window_texture_cache_stats', I, P, C.POINTER(CacheStats))
        self.cache_open = False
        super().__init__(window, renderer, frames, store, simulation_hz, catalog)
        if self.configure_cache(window, cache_budget) != 0:
            super().close()
            raise RuntimeError('Could not enable the GPU texture cache')
        self.cache_open = True

    def cache_stats(self):
        stats = CacheStats()
        if not self.cache_open or self.read_cache_stats(self.window, C.byref(stats)) != 0:
            raise RuntimeError('The GPU texture cache is unavailable')
        return stats

    def close(self):
        if self.cache_open:
            # Device teardown also releases the cache if the window is already closed.
            self.configure_cache(self.window, 0)
            self.cache_open = False
        super().close()
