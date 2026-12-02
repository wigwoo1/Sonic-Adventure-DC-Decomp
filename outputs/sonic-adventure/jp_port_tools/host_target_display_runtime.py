"""Own an optional Direct3D scratch-target pool for a paced display session."""

import ctypes as C

from host_display_runtime import I, P, Q, S, U
from host_texture_pool import PooledDisplayRuntime
from native_packet_test_support import bind


class TargetStats(C.Structure):
    _fields_ = [(name, Q) for name in ('color_creations', 'depth_creations', 'color_hits', 'depth_hits')]
    _fields_ += [('retained_bytes', S), ('retained_targets', U)]


class TargetDisplayRuntime(PooledDisplayRuntime):
    """Keep color and depth targets across settings reloads until the session closes."""

    def __init__(self, window, renderer, frames, store, simulation_hz, catalog=None, *,
                 target_budget, cache_budget, catalog_budget, texture_pool_budget):
        if not 0 < target_budget <= S(-1).value:
            raise ValueError('The target pool budget must be a positive native size')
        library = C.CDLL(str(renderer))
        self.configure_targets = bind(library, 'jp_window_set_target_pool', I, P, S)
        self.read_target_stats = bind(library, 'jp_window_target_pool_stats', I, P, C.POINTER(TargetStats))
        self.targets_open = False
        super().__init__(window, renderer, frames, store, simulation_hz, catalog, cache_budget=cache_budget,
                         catalog_budget=catalog_budget, texture_pool_budget=texture_pool_budget)
        if self.configure_targets(window, target_budget) != 0:
            super().close()
            raise RuntimeError('Could not enable the render target pool')
        self.targets_open = True

    def target_stats(self):
        result = TargetStats()
        if not self.targets_open or self.read_target_stats(self.window, C.byref(result)) != 0:
            raise RuntimeError('The render target pool is unavailable')
        return result

    def close(self):
        if self.targets_open:
            # The renderer also releases the pool during device teardown.
            self.configure_targets(self.window, 0)
            self.targets_open = False
        super().close()
