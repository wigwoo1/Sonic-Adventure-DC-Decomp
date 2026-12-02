"""Keep the fixed-step host responsive when DXGI's presentation queue is busy."""

import ctypes as C

from host_display_runtime import Failure, I, P
from host_target_display_runtime import TargetDisplayRuntime
from native_packet_test_support import bind

JP_PRESENT_BUSY = 102
JP_PRESENT_OCCLUDED = 103


class TryPresentRuntime(TargetDisplayRuntime):
    def __init__(self, window, renderer, *args, **kwargs):
        library = C.CDLL(str(renderer))
        self.try_present = bind(library, 'jp_window_try_present', I, P, C.POINTER(Failure))
        self.pending_presentation = None
        self.busy_attempts = 0
        self.occluded_attempts = 0
        super().__init__(window, renderer, *args, **kwargs)

    def apply(self, pending):
        super().apply(pending)
        self.pending_presentation = None

    def render(self, frame, config):
        self.pending_presentation = None
        return super().render(frame, config)

    def close(self):
        self.pending_presentation = None
        super().close()

    def step(self, advance_simulation, acquire_frame, config):
        batch = self.next_batch()
        if batch is None:
            return None
        if batch.simulation_steps:
            advance_simulation(batch.simulation_steps)
        if not batch.presentation_intervals:
            return batch, None

        if self.pending_presentation is None:
            self.pending_presentation = self.render(acquire_frame(), config)
        failure = Failure()
        code = self.try_present(self.window, C.byref(failure))
        if code == JP_PRESENT_BUSY:
            self.busy_attempts += 1
            return batch, None
        if code == JP_PRESENT_OCCLUDED:
            self.occluded_attempts += 1
            return batch, None
        if code != 0:
            raise RuntimeError(f'Display presentation failed ({code}, {failure.hresult:#x})')
        result = self.pending_presentation
        self.pending_presentation = None
        return batch, result
