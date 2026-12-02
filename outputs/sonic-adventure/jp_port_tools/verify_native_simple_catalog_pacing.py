"""Run catalog-backed action captures through the Windows fixed-step loop."""

import ctypes as C
from ctypes.wintypes import LPCWSTR
import math
from pathlib import Path

from hd_texture_catalog import TextureCatalog
from host_display_panel import Settings, SettingsStore
from host_display_preview import MovingTriangle, PHASE_DENOMINATOR, open_display
from host_preview_build import preview_libraries
from native_gpu_test_support import Config, Failure, F, I, P, Q, S, U
from native_packet_test_support import Decoder, Failure as PacketFailure, Plan, bind
from verify_native_character_tree import Node
from verify_native_gpu import expected, png, sha


class CatalogActionQueue:
    def __init__(self, frames, catalog, count, spans, action):
        callback = C.CFUNCTYPE(I, P)
        self.capture_action = bind(frames, 'jp_simple_model_catalog_capture', I, P, S, P, S, callback, P, P)
        self.release = bind(frames, 'jp_frame_release', I, Q)
        self.live_frames = bind(frames, 'jp_frames_live_count', U)
        self.scope = catalog, count, spans, len(spans)
        self.node = Node.from_address(action.object)
        self.origin = self.node.pos[0]
        draw = bind(frames, 'njSimpleAction', None, P, F)

        @callback
        def emit(_):
            draw(C.byref(action), 0)
            return 0

        self.emit = emit

    @staticmethod
    def offset(step):
        return 0.375 * math.sin(step * math.pi / 90)

    def capture(self, step, offset=None, rectangles=()):
        assert offset is None and not rectangles
        frame = Q()
        self.node.pos[0] = self.origin + self.offset(step)
        try:
            status = self.capture_action(*self.scope, self.emit, None, C.byref(frame))
            if status or not frame.value:
                raise RuntimeError(f'Could not capture the catalog action ({status})')
            return frame.value
        finally:
            self.node.pos[0] = self.origin


def check_pixels(renderer, frame, config, image, pose):
    decoder = Decoder(renderer)
    pointer = P()
    failure = PacketFailure()
    assert decoder.frame(frame, 64 << 20, C.byref(pointer), C.byref(failure)) == 0
    try:
        plan = Plan.from_address(pointer.value)
        assert plan.triangle_count == 1 and plan.vertex_count == 3
        horizontal = 128 * CatalogActionQueue.offset(pose)
        assert all(abs(plan.vertices[i].x - (x + horizontal)) < 0.01
                   for i, x in enumerate((288, 416, 352)))
        compared = colored = 0
        for y in range(0, config.height, 2):
            for x in range(0, config.width, 2):
                want, edge = expected(plan, config, x, y, {})
                if edge:
                    continue
                offset = (y * config.width + x) * 4
                got = image[offset:offset + 4]
                assert max(abs(a - b) for a, b in zip(got, want)) <= 2, (x, y, got, want)
                compared += 1
                colored += any(got[:3])
        assert compared > 19000 and colored > 25
        return compared
    finally:
        decoder.destroy(pointer)


def verify_pacing(frames, catalog, count, spans, action, renderer_build, settings_dll, output):
    renderer, _, _ = preview_libraries(renderer_build)
    output.mkdir()
    settings = output / 'display-settings.bin'
    store = SettingsStore(settings_dll, settings)
    texture_catalog = TextureCatalog(output / 'local-catalog')
    queue = CatalogActionQueue(frames, catalog, count, spans, action)
    results = []
    for target in (60, 120, 240):
        assert store.save(Settings(320, 240, 100, target, 0, 0, 0, 0)) == 0
        with open_display(renderer, frames, store, texture_catalog, present_mode='buffered') as (display, video):
            handle = bind(C.WinDLL('kernel32'), 'GetModuleHandleW', P, LPCWSTR)
            assert handle('jp_native_frames.dll') == frames._handle and queue.live_frames() == 0
            config = Config.make(320, 240, textures=0)
            config.logical_width, config.logical_height = 640, 480
            config.clear_rgba[:] = (0, 0, 0, 1)
            scene = MovingTriangle(queue, display)
            ticks = intervals = presents = 0

            def advance(steps):
                nonlocal ticks
                ticks += steps

            def acquire():
                phase = display.clock.timing.simulation_phase / PHASE_DENOMINATOR
                pose = max(0, ticks - 1 + phase)
                return scene.acquire(ticks, pose_step=pose)

            try:
                display.render(scene.acquire(0, pose_step=0), config)
                assert display.clock_rebase(C.byref(display.clock))
                start, frequency = display.clock.last_counter, display.clock.frequency
                elapsed = 0
                while elapsed < frequency:
                    outcome = display.step(advance, acquire, config)
                    assert outcome is not None, 'The native catalog preview window closed early.'
                    batch, presentation = outcome
                    intervals += batch.presentation_intervals
                    elapsed = display.clock.last_counter - start
                    if presentation is not None:
                        presents += 1
                        assert presentation.report.triangles == 1
                        assert not (presentation.report.shader_texture_bindings or
                                    presentation.report.shader_sampler_bindings or
                                    presentation.report.texture_uploads)
                assert ticks == elapsed * 60 // frequency
                assert intervals == elapsed * target // frequency and 0 < presents <= intervals
                if target > 60:
                    assert scene.interpolated_frames > 2
                frame = acquire()
                display.render(frame, config)
                pose = scene.pose[1]
                assert ticks - 1 <= pose < ticks
                buffer = C.create_string_buffer(320 * 240 * 4)
                failure = Failure()
                assert bind(video, 'jp_window_readback', I, P, P, S, P)(
                    display.window, buffer, len(buffer), C.byref(failure)) == 0
                compared = check_pixels(renderer, frame, config, buffer.raw, pose)
                shot = output / f'catalog-action-{target}.png'
                png(shot, 320, 240, buffer.raw)
                results.append(dict(target_fps=target, simulation_steps=ticks, presentation_intervals=intervals,
                                    accepted_presents=presents, captured_frames=scene.captured,
                                    elapsed_ns=elapsed * 1_000_000_000 // frequency,
                                    interpolated_frames=scene.interpolated_frames, captured_pose=pose,
                                    pixels_compared=compared, screenshot_sha256=sha(shot)))
            finally:
                scene.close()
                assert queue.live_frames() == 0 and queue.node.pos[0] == queue.origin
    return dict(results=results, retained_frames_released=True, source_pose_restored=True,
                verifier_sha256=sha(Path(__file__)), renderer_sha256=sha(renderer), settings_dll_sha256=sha(settings_dll))
