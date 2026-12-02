"""Run catalog-backed action captures through the Windows fixed-step loop."""

import ctypes as C
from ctypes.wintypes import LPCWSTR
import math
from pathlib import Path

from hd_texture_catalog import TextureCatalog
from host_catalog_hierarchy import (CHILD_ANGLES, CHILD_POSITIONS, MOTION_FRAMES, POSITION_KEYS,
                                    ROOT_ANGLES, HierarchyTrack, PositionKey)
from host_display_panel import Settings, SettingsStore
from host_display_preview import MovingTriangle, PHASE_DENOMINATOR, open_display
from host_preview_build import preview_libraries
from native_gpu_test_support import Config, Failure, F, I, P, Q, S, U
from native_packet_test_support import Decoder, Failure as PacketFailure, Plan, bind
from verify_native_action_poses import Action, Motion
from verify_native_character_tree import Node
from verify_native_gpu import expected, png, sha


LOCAL_VERTICES = ((-0.5, 0), (0.5, 0), (0, 0.5))


def linear_sample(keys, sample):
    for (start, a), (end, b) in zip(keys, keys[1:]):
        if sample < end:
            return a + (b - a) * (sample - start) / (end - start)
    return keys[-1][1]


def transform_point(local, translate, angle):
    theta = angle * math.tau / 65536
    cosine, sine = math.cos(theta), math.sin(theta)
    x = translate[0] + cosine * local[0] - sine * local[1]
    y = translate[1] + sine * local[0] + cosine * local[1]
    return x, y


def project(local, translate, angle=0):
    x, y = transform_point(local, translate, angle)
    return 320 + 128 * x, 240 - 128 * y


class PositionData(C.Structure):
    _fields_ = [('keys', C.POINTER(PositionKey)), ('count', U)]


class PositionTrack:
    def __init__(self, node):
        self.keys = (PositionKey * len(POSITION_KEYS))(*[
            PositionKey(tick, (F * 3)(x, 0, 0)) for tick, x in POSITION_KEYS])
        self.data = PositionData(self.keys, len(self.keys))
        self.motion = Motion(C.addressof(self.data), MOTION_FRAMES, 1, 1)
        self.action = Action(node, C.addressof(self.motion))

    @staticmethod
    def expected_x(sample):
        return linear_sample(POSITION_KEYS, sample)


def hierarchy_vertices(sample):
    origin = (linear_sample(POSITION_KEYS, sample), 0)
    root_z = int(linear_sample(ROOT_ANGLES, sample))
    child_z = int(linear_sample(CHILD_ANGLES, sample))
    child_x = linear_sample(CHILD_POSITIONS, sample)
    child_origin = transform_point((child_x, 0.125), origin, root_z)
    return [project(v, origin, root_z) for v in LOCAL_VERTICES] + [
        project(v, child_origin, root_z + child_z) for v in LOCAL_VERTICES]


class CatalogActionQueue:
    def __init__(self, frames, catalog, count, spans, action, *, keyed=False, hierarchy=False):
        callback = C.CFUNCTYPE(I, P)
        self.capture_action = bind(frames, 'jp_simple_model_catalog_capture', I, P, S, P, S, callback, P, P)
        self.release = bind(frames, 'jp_frame_release', I, Q)
        self.live_frames = bind(frames, 'jp_frames_live_count', U)
        self.scope = catalog, count, spans, len(spans)
        self.node = Node.from_address(action.object)
        self.origin = self.node.pos[0]
        self.original_node = bytes(self.node)
        self.hierarchy = hierarchy
        self.track = (HierarchyTrack(action.object) if hierarchy else
                      PositionTrack(action.object) if keyed else None)
        self.triangles = 2 if hierarchy else 1
        drawn_action = self.track.action if self.track is not None else action
        self.sample = 0.0
        draw = bind(frames, 'njSimpleAction', None, P, F)

        @callback
        def emit(_):
            draw(C.byref(drawn_action), self.sample)
            return 0

        self.emit = emit

    @staticmethod
    def offset(step):
        return 0.375 * math.sin(step * math.pi / 90)

    def expected_vertices(self, step):
        sample = step % MOTION_FRAMES
        if self.hierarchy:
            return hierarchy_vertices(sample)
        x = self.track.expected_x(sample) if self.track is not None else self.origin + self.offset(step)
        return [project(v, (x, 0)) for v in LOCAL_VERTICES]

    def nodes_unchanged(self):
        return (bytes(self.node) == self.original_node and
                (not self.hierarchy or self.track.nodes_unchanged()))

    def capture_motion_frame(self, sample):
        self.sample = sample
        frame = Q()
        status = self.capture_action(*self.scope, self.emit, None, C.byref(frame))
        if status or not frame.value:
            raise RuntimeError(f'Could not capture the catalog action ({status})')
        return frame.value

    def capture(self, step, offset=None, rectangles=()):
        assert offset is None and not rectangles
        if self.track is not None:
            return self.capture_motion_frame(step % MOTION_FRAMES)
        self.node.pos[0] = self.origin + self.offset(step)
        try:
            return self.capture_motion_frame(0)
        finally:
            self.node.pos[0] = self.origin


def check_vertices(plan, expected_vertices):
    assert plan.triangle_count == len(expected_vertices)//3 and plan.vertex_count == len(expected_vertices)
    observed = [(plan.vertices[i].x, plan.vertices[i].y) for i in range(plan.vertex_count)]
    assert all(abs(x-want_x)<0.08 and abs(y-want_y)<0.08
               for (x,y),(want_x,want_y) in zip(observed,expected_vertices)), (observed,expected_vertices)
    return observed


def capture_vertices(queue, decoder, sample):
    frame = queue.capture(sample)
    pointer = P()
    failure = PacketFailure()
    try:
        assert decoder.frame(frame, 64 << 20, C.byref(pointer), C.byref(failure)) == 0
        plan = Plan.from_address(pointer.value)
        return check_vertices(plan, queue.expected_vertices(sample))
    finally:
        if pointer.value:
            decoder.destroy(pointer)
        assert queue.release(frame) == 0


def verify_keys(frames, decoder, queue):
    checks = []
    for sample in (0, 7.5, 14.75, 15, 15.25, 25.5, 35.75, 36, 36.25, 50.5,
                   62.75, 63, 63.25, 72.5, 77.75, 78, 78.25, 87.5, 94.75, 95, 95.75, 96, 96.25):
        vertices = capture_vertices(queue, decoder, sample)
        checks.append(dict(presentation_sample=sample, motion_sample=sample % MOTION_FRAMES,
                           projected_x=[v[0] for v in vertices]))
        if queue.hierarchy:
            checks[-1]['projected_y'] = [v[1] for v in vertices]
    frame = queue.capture_motion_frame(MOTION_FRAMES)
    try:
        size = S()
        frame_list = bind(frames, 'jp_frame_list', P, Q, U, P)
        assert not frame_list(frame, 0, C.byref(size)) and not size.value
    finally:
        assert queue.release(frame) == 0
    assert queue.live_frames() == 0 and queue.nodes_unchanged()
    return dict(samples=checks, out_of_range_frame_empty=True, cyclic_boundary_verified=True)


def check_pixels(renderer, frame, config, image, expected_vertices):
    decoder = Decoder(renderer)
    pointer = P()
    failure = PacketFailure()
    assert decoder.frame(frame, 64 << 20, C.byref(pointer), C.byref(failure)) == 0
    try:
        plan = Plan.from_address(pointer.value)
        check_vertices(plan, expected_vertices)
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


def verify_pacing(frames, catalog, count, spans, action, renderer_build, settings_dll, output, *,
                  keyed=False, hierarchy=False):
    renderer, _, _ = preview_libraries(renderer_build)
    output.mkdir()
    settings = output / 'display-settings.bin'
    store = SettingsStore(settings_dll, settings)
    texture_catalog = TextureCatalog(output / 'local-catalog')
    keyed |= hierarchy
    queue = CatalogActionQueue(frames, catalog, count, spans, action, keyed=keyed, hierarchy=hierarchy)
    decoder = Decoder(renderer)
    key_results = verify_keys(frames, decoder, queue) if keyed else None
    seconds = 2 if keyed else 1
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
            loop_pose = None
            loop_rendered = False

            def advance(steps):
                nonlocal ticks, loop_pose
                ticks += steps
                if keyed and loop_pose is None and ticks > MOTION_FRAMES:
                    loop_pose = ticks - 1
                    capture_vertices(queue, decoder, loop_pose)

            def acquire():
                nonlocal loop_rendered
                phase = display.clock.timing.simulation_phase / PHASE_DENOMINATOR
                pose = max(0, ticks - 1 + phase)
                loop_rendered |= pose >= MOTION_FRAMES
                return scene.acquire(ticks, pose_step=pose)

            try:
                display.render(scene.acquire(0, pose_step=0), config)
                assert display.clock_rebase(C.byref(display.clock))
                start, frequency = display.clock.last_counter, display.clock.frequency
                elapsed = 0
                while elapsed < seconds * frequency:
                    outcome = display.step(advance, acquire, config)
                    assert outcome is not None, 'The native catalog preview window closed early.'
                    batch, presentation = outcome
                    intervals += batch.presentation_intervals
                    elapsed = display.clock.last_counter - start
                    if presentation is not None:
                        presents += 1
                        assert presentation.report.triangles == queue.triangles
                        assert not (presentation.report.shader_texture_bindings or
                                    presentation.report.shader_sampler_bindings or
                                    presentation.report.texture_uploads)
                assert ticks == elapsed * 60 // frequency
                assert intervals == elapsed * target // frequency and 0 < presents <= intervals
                if target > 60:
                    assert scene.interpolated_frames > 2
                if keyed:
                    assert loop_pose is not None
                rendered_in_timed_loop = loop_rendered
                frame = acquire()
                display.render(frame, config)
                pose = scene.pose[1]
                assert ticks - 1 <= pose < ticks
                buffer = C.create_string_buffer(320 * 240 * 4)
                failure = Failure()
                assert bind(video, 'jp_window_readback', I, P, P, S, P)(
                    display.window, buffer, len(buffer), C.byref(failure)) == 0
                compared = check_pixels(renderer, frame, config, buffer.raw, queue.expected_vertices(pose))
                shot = output / f'catalog-action-{target}.png'
                png(shot, 320, 240, buffer.raw)
                result = dict(target_fps=target, simulation_steps=ticks, presentation_intervals=intervals,
                              accepted_presents=presents, captured_frames=scene.captured,
                              elapsed_ns=elapsed * 1_000_000_000 // frequency,
                              interpolated_frames=scene.interpolated_frames, captured_pose=pose,
                              pixels_compared=compared, screenshot_sha256=sha(shot))
                if keyed:
                    result.update(loop_seen_during_pacing=True, loop_probe_pose=loop_pose,
                                  loop_rendered_in_timed_run=rendered_in_timed_loop,
                                  captured_motion_frame=pose % MOTION_FRAMES)
                results.append(result)
            finally:
                scene.close()
                assert queue.live_frames() == 0 and queue.nodes_unchanged()
    report = dict(results=results, retained_frames_released=True, source_pose_restored=True,
                  verifier_sha256=sha(Path(__file__)), renderer_sha256=sha(renderer),
                  settings_dll_sha256=sha(settings_dll))
    if key_results is not None:
        report.update(keyed_motion=key_results, authored_position_keys=POSITION_KEYS)
    if hierarchy:
        report.update(hierarchy_nodes=2, child_position_keys=CHILD_POSITIONS,
                      root_angle_keys=ROOT_ANGLES, child_angle_keys=CHILD_ANGLES)
    return report
