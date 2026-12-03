"""Qualify original fade/time tail inside the actual initialized game runtime."""

import ctypes as C
import json
import time
from collections import Counter

from native_packet_test_support import bind
from native_gpu_test_support import Failure
from verify_native_gpu import png
from native_present_test_support import Info as PresentInfo
from native_packet_test_support import Decoder, Plan, Failure as PacketFailure
from native_video_test_support import Snapshot
from verify_native_gpu_fog import lookup


def verify_in_game(manifest, frames, logos, present, window, output, check):
    integer = C.c_int32
    elapsed = integer.in_dll(frames, 'play_time')
    steps = integer.in_dll(frames, 'frame_step_count')
    original_elapsed, original_steps = elapsed.value, steps.value
    count = bind(frames, 'play_time_count', None)
    get = bind(frames, 'play_time_get', integer)
    observations = []
    try:
        elapsed.value = 1234
        expected = 1234
        for amount in (0, 1, 2, 4):
            steps.value = amount
            count()
            expected += amount
            check(elapsed.value == get() == expected,
                  'original play-time tail adds actual shared steps ' + str(amount))
            observations.append(dict(steps=amount, play_time=elapsed.value))
    finally:
        elapsed.value, steps.value = original_elapsed, original_steps
    color = C.c_uint32()
    set_cover = bind(logos, 'fade_set_cover', None, C.c_void_p)
    get_cover = bind(logos, 'fade_get_cover', None, C.c_void_p)
    draw_cover = bind(logos, 'fade_draw_cover', None)
    get_cover(C.byref(color))
    saved = color.value
    render = bind(present, 'kmRender', C.c_uint32)
    poll = bind(present, 'jp_present_poll', C.c_int)
    snapshot = bind(present, 'jp_present_snapshot', C.c_int, C.c_void_p)
    flip = bind(present, 'kmFlipFrameBuffer', C.c_uint32)
    reset = bind(present, 'kmResetPointer', None)
    gpu = C.CDLL(manifest['GPU_DLL'])
    readback = bind(gpu, 'jp_window_readback', C.c_int, C.c_void_p, C.c_void_p,
                    C.c_size_t, C.c_void_p)
    copy_job = bind(gpu, 'jp_window_copy_job', C.c_int, C.c_void_p, C.c_uint64, C.c_void_p)
    width, height = 640, 480
    expected_cover = {}

    def pixels(cover=False):
        buffer, failure = C.create_string_buffer(width * height * 4), Failure()
        check(render() == 0, 'original tail submits actual native GPU frame')
        deadline = time.perf_counter() + 5
        while True:
            code = poll()
            check(code in (0, 12), 'native fade-cover GPU completion polling')
            if code == 0:
                break
            if time.perf_counter() >= deadline:
                raise RuntimeError('Native fade-cover GPU completion timed out.')
            time.sleep(0.001)
        state = PresentInfo()
        check(snapshot(C.byref(state)) == 0 and state.ready and state.job,
              'completed native cover job remains owned before presentation')
        if cover:
            decoder = Decoder(manifest['GPU_DLL'])
            plan, packet_failure = C.c_void_p(), PacketFailure()
            check(decoder.frame(state.frame, 4 << 20, C.byref(plan), C.byref(packet_failure)) == 0,
                  'original cover packet decoded while its frame remains owned')
            try:
                packet = C.cast(plan, C.POINTER(Plan)).contents
                check(packet.batch_count == 1 and packet.vertex_count == 4,
                      'original cover emits one four-vertex native polygon')
                batch = packet.batches[0]
                tsp, pcw = batch.header[2], batch.header[0]
                vertices = [packet.vertices[i] for i in range(packet.vertex_count)]
                check(not pcw & 8 and all(list(v.base) == list(vertices[0].base) for v in vertices),
                      'original cover remains untextured with uniform vertex color')
                video = Snapshot()
                frame_video = bind(frames, 'jp_frame_video', C.c_int, C.c_uint64, C.POINTER(Snapshot))
                check(frame_video(state.frame, C.byref(video)) == 0, 'cover uses its captured video state')
                mode = (tsp >> 22) & 3
                check(mode in (0, 2) and ((tsp >> 29) & 7, (tsp >> 26) & 7) == (4, 5),
                      'cover uses expected fog and original alpha-blend modes')
                check(all(v.inv_w == vertices[0].inv_w for v in vertices), 'cover fog depth is uniform')
                fog = lookup(vertices[0].inv_w, video.fog_density, video.fog_table) if mode == 0 else 0
                base = list(vertices[0].base)
                check(base[3] == 1, 'original opaque cover packet retains full alpha')
                fog_rgb = [(video.fog_color >> shift & 255) / 255 for shift in (16, 8, 0)]
                expected_cover.update(rgba=[round((base[i] * (1 - fog) + fog_rgb[i] * fog) * 255)
                                            for i in range(3)] + [255], fog_mode=mode,
                                      fog_factor=fog, fog_color=video.fog_color,
                                      fog_density=video.fog_density, reciprocal_depth=vertices[0].inv_w)
            finally:
                decoder.destroy(plan)
        check(copy_job(window, state.job, C.byref(failure)) == 0,
              'completed cover job copied before swap-chain flip')
        check(readback(window, buffer, len(buffer), C.byref(failure)) == 0,
              'native fade cover backbuffer readback')
        check(flip() == 0, 'cover job presents through actual native flip and retirement')
        reset()
        return buffer.raw

    try:
        bind(frames, 'njSetBackColor', None, C.c_uint32, C.c_uint32, C.c_uint32)(0, 0, 0)
        color.value = 0
        set_cover(C.byref(color))
        baseline = pixels()
        draw_cover()
        transparent = pixels()
        check(transparent == baseline, 'zero-alpha original cover leaves actual frame unchanged')
        color.value = 0xff172d43
        set_cover(C.byref(color))
        draw_cover()
        opaque = pixels(cover=True)
        png(output / 'dispatcher-cover.png', width, height, opaque)
        histogram = Counter(opaque[i:i + 4] for i in range(0, len(opaque), 4))
        (output / 'cover_pixels.json').write_text(json.dumps(dict(
            unfogged_rgba=[23, 45, 67, 255], captured_state_oracle=expected_cover,
            most_common=[dict(rgba=list(pixel), count=count) for pixel, count in histogram.most_common(12)],
            differing_pixels=sum(count for pixel, count in histogram.items()
                                 if pixel != bytes(expected_cover['rgba']))), indent=2) + '\n')
        check(opaque == bytes(expected_cover['rgba']) * (width * height),
              'original opaque cover matches captured-state oracle at every native framebuffer pixel')
        actual = C.c_uint32()
        get_cover(C.byref(actual))
        check(actual.value == color.value, 'draw and existing cover getters share one original color owner')
    finally:
        color.value = saved
        set_cover(C.byref(color))
    (output / 'dispatcher_tail.json').write_text(json.dumps(dict(
        time_observations=observations, zero_alpha_frame_unchanged=True,
        opaque_frame_all_pixels_verified=True, shared_cover_owner=True, captured_state_oracle=expected_cover,
        original_dispatcher_integrated=False), indent=2) + '\n')
