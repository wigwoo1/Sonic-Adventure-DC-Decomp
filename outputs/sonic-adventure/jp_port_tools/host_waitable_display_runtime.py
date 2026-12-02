"""Gate fresh rendering on DXGI queue readiness without blocking simulation."""

import ctypes as C

from host_display_runtime import Failure, I, P
from host_try_present_runtime import JP_PRESENT_BUSY, JP_PRESENT_OCCLUDED, TryPresentRuntime
from native_packet_test_support import bind


JP_WINDOW_WAITABLE_NOT_READY = 105


class WaitableDisplayRuntime(TryPresentRuntime):
    def __init__(self, window, renderer, *args, **kwargs):
        library = C.CDLL(str(renderer))
        self.try_begin = bind(library, 'jp_window_try_begin_frame', I, P, C.POINTER(Failure))
        self.queue_not_ready = 0
        super().__init__(window, renderer, *args, **kwargs)

    def step(self, advance_simulation, acquire_frame, config):
        batch = self.next_batch()
        if batch is None:
            return None
        if batch.simulation_steps:
            advance_simulation(batch.simulation_steps)
        if not batch.presentation_intervals:
            return batch, None

        failure = Failure()
        if self.pending_presentation is None:
            code = self.try_begin(self.window, C.byref(failure))
            if code == JP_WINDOW_WAITABLE_NOT_READY:
                self.queue_not_ready += 1
                return batch, None
            if code:
                raise RuntimeError(f'Display readiness check failed ({code}, {failure.hresult:#x})')
            self.pending_presentation = self.render(acquire_frame(), config)

        code = self.try_present(self.window, C.byref(failure))
        if code == JP_PRESENT_BUSY:
            self.busy_attempts += 1
            return batch, None
        if code == JP_PRESENT_OCCLUDED:
            self.occluded_attempts += 1
            return batch, None
        if code:
            raise RuntimeError(f'Display presentation failed ({code}, {failure.hresult:#x})')
        result = self.pending_presentation
        self.pending_presentation = None
        return batch, result
