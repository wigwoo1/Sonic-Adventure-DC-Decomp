"""Windows display settings, fixed-step timing, and HD catalog coordination."""

import ctypes as C
from dataclasses import dataclass
from ctypes import wintypes

from hd_texture_catalog import CatalogSelection, FrameTextures, Replacement, TextureFallback
from native_gpu_test_support import Failure, Report
from native_packet_test_support import bind
from verify_native_paced_presentation import Batch, Clock


I, P, Q, S, U = C.c_int, C.c_void_p, C.c_uint64, C.c_size_t, C.c_uint32
JP_GPU_BUDGET, JP_GPU_ALLOCATION = 7, 8


class OutputResizeError(RuntimeError):
    pass


@dataclass(frozen=True)
class Presentation:
    content: tuple
    report: Report
    uploaded_texels: int
    hd_uploads: int
    hd_fallbacks: tuple = ()


class DisplayRuntime:
    """Consume retained frames on the window's thread. The caller owns frames."""

    def __init__(self, window, renderer, frames, store, simulation_hz, catalog=None):
        self.window = window
        self.store = store
        self.catalog = catalog
        self.texture_reader_inputs = renderer, frames
        self.texture_reader = FrameTextures(renderer, frames) if catalog is not None else None
        self.textures = self.texture_reader
        self.catalog_cache = None
        video = C.CDLL(str(renderer))
        timing = store.library
        self.clock = Clock()
        self.clock_open = bind(timing, 'host_frame_timing_win32_open', I, C.POINTER(Clock), U, U)
        self.clock_close = bind(timing, 'host_frame_timing_win32_close', None, C.POINTER(Clock))
        self.clock_next = bind(timing, 'host_frame_timing_win32_next', I, C.POINTER(Clock), C.POINTER(Batch))
        self.clock_rebase = bind(timing, 'host_frame_timing_win32_rebase', I, C.POINTER(Clock))
        self.set_fps = bind(timing, 'host_frame_timing_set_fps', I, P, U)
        self.window_size = bind(video, 'jp_window_size', I, P, P, P)
        self.resize = bind(video, 'jp_window_resize', I, P, U, U, P)
        self.pump = bind(video, 'jp_window_pump', I, P)
        self.draw = bind(video, 'jp_window_render_hd_textures', I, P, Q, P, U, U, U, U, I, P, S, P, P, P, P, P)
        self.present = bind(video, 'jp_window_present', I, P, U, P)
        self.peek = bind(C.WinDLL('user32'), 'PeekMessageW', I, C.POINTER(wintypes.MSG), P, U, U, U)

        pending = store.load()
        if not self.clock_open(C.byref(self.clock), simulation_hz, pending.fps):
            raise RuntimeError('Could not open the Windows frame clock')
        try:
            self.apply(pending)
            if not self.clock_rebase(C.byref(self.clock)):
                raise RuntimeError('Could not start the Windows frame clock')
        except BaseException:
            self.close()
            raise

    def close(self):
        self.clock_close(C.byref(self.clock))
        self.catalog_cache = None

    def __enter__(self):
        return self

    def __exit__(self, _kind, _error, _trace):
        self.close()

    def apply(self, pending):
        """Apply a settings structure already validated by the native store."""
        width, height = U(), U()
        if self.window_size(self.window, C.byref(width), C.byref(height)) != 0:
            raise RuntimeError('The display window is unavailable')
        size = pending.output_width, pending.output_height
        if size != (width.value, height.value):
            failure = Failure()
            if self.resize(self.window, *size, C.byref(failure)) != 0:
                raise OutputResizeError(f'Could not resize the output window ({failure.hresult:#x})')
        if not self.set_fps(C.byref(self.clock.timing), pending.fps):
            raise RuntimeError('Could not update the frame rate limit')
        self.settings = pending
        self.catalog_cache = None

    def reload(self):
        self.apply(self.store.load())

    def next_batch(self):
        """Wait for work. Return None if the window closes or WM_QUIT is pending."""
        batch = Batch()
        while True:
            event = self.clock_next(C.byref(self.clock), C.byref(batch))
            if event == 1:
                return batch
            if event == 0:
                message = wintypes.MSG()
                if self.peek(C.byref(message), None, 0x12, 0x12, 0) or not self.pump(self.window):
                    return None
            elif event != 2 or not self.clock_rebase(C.byref(self.clock)):
                raise RuntimeError('The Windows frame clock failed')

    def render(self, frame, config):
        settings = self.settings
        entries = None
        fallbacks = ()
        key = None
        if settings.hd_textures and settings.texture_percent:
            if self.catalog is None:
                fallbacks = (TextureFallback('catalog-unavailable'),)
            else:
                palette = self.texture_palette(config)
                key = frame, self.catalog, config.budget, palette, config.stride_pixels
                if self.catalog_cache is None or self.catalog_cache[0] != key:
                    if self.textures is None:
                        self.textures = self._texture_reader()
                    self.catalog_cache = key, self.textures.collect_with_fallbacks(
                        frame, self.catalog, config.budget, palette, config.stride_pixels)
                selection = self.catalog_cache[1]
                entries, fallbacks = selection.entries, selection.fallbacks

        presentation, code, failure = self._draw_frame(frame, config, entries, fallbacks)
        if entries and code in (JP_GPU_BUDGET, JP_GPU_ALLOCATION):
            reason = 'render-budget' if code == JP_GPU_BUDGET else 'render-allocation'
            fallbacks += (TextureFallback(reason),)
            budget_failure = code == JP_GPU_BUDGET
            presentation, code, failure = self._draw_frame(frame, config, None, fallbacks)
            if code == 0 and budget_failure:
                self._remember_budget_fallback(key, CatalogSelection((Replacement * 0)(), [], fallbacks))
        if code != 0:
            raise RuntimeError(f'Display rendering failed ({code}, {failure.hresult:#x})')
        return presentation

    def _remember_budget_fallback(self, key, selection):
        self.catalog_cache = key, selection

    def _draw_frame(self, frame, config, entries, fallbacks):
        settings = self.settings
        region, report, uploads, replacements, failure = (U * 4)(), Report(), Q(), U(), Failure()
        code = self.draw(self.window, frame, C.byref(config), settings.aspect_width, settings.aspect_height,
                         settings.render_percent, settings.texture_percent, bool(entries), entries,
                         len(entries) if entries is not None else 0, region, C.byref(report),
                         C.byref(uploads), C.byref(replacements), C.byref(failure))
        return Presentation(tuple(region), report, uploads.value, replacements.value, fallbacks), code, failure

    @staticmethod
    def texture_palette(config):
        return tuple(C.cast(config.palette, C.POINTER(U))[:config.palette_entries]) if config.palette else ()

    def _texture_reader(self):
        if self.texture_reader is None:
            self.texture_reader = FrameTextures(*self.texture_reader_inputs)
        return self.texture_reader

    def capture_texture_jobs(self, frame, config, jobs, scale=2):
        """Export texture jobs explicitly while the caller still owns the frame."""
        from supir_texture_bridge import export_frame_jobs

        return export_frame_jobs(self._texture_reader(), frame, config.budget, jobs, scale,
                                 self.texture_palette(config), config.stride_pixels)

    def step(self, advance_simulation, acquire_frame, config):
        """Invoke simulation before a due Present. Return None on window close."""
        batch = self.next_batch()
        if batch is None:
            return None
        if batch.simulation_steps:
            advance_simulation(batch.simulation_steps)
        presentation = None
        if batch.presentation_intervals:
            presentation = self.render(acquire_frame(), config)
            error = Failure()
            if self.present(self.window, 0, C.byref(error)) != 0:
                raise RuntimeError(f'Display presentation failed ({error.hresult:#x})')
        return batch, presentation
