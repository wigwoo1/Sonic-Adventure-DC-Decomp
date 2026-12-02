"""Qualify scoped action capture, queue recovery and retained GPU consumption."""

from contextlib import ExitStack
import ctypes as C
from ctypes.wintypes import LPCWSTR
import json
from pathlib import Path

from native_gpu_test_support import Config, Failure, GPU, Report, F, I, P, Q, S, U
from native_packet_test_support import Decoder, Plan, Failure as PacketFailure, bind
from native_texture_test_support import Info, List, Name, Record, Runtime, field
from verify_native_gpu import expected, png, sha


def verify_capture(frames, catalog, span_count, scratch, action, model, renderer_build, output):
    renderer_manifest = renderer_build / 'build_verification.json'
    manifest = json.loads(renderer_manifest.read_bytes())
    renderer = Path(manifest['DLL'])
    assert sha(renderer) == manifest['DLL_sha256']
    output.mkdir()
    callback_type = C.CFUNCTYPE(I, P)
    capture = bind(frames, 'jp_simple_model_catalog_capture', I, P, S, P, S, callback_type, P, P)
    begin = bind(frames, 'jp_simple_model_scope_begin_catalog', I, P, S, P, S)
    end = bind(frames, 'jp_simple_model_scope_end', I)
    action_draw = bind(frames, 'njSimpleAction', None, P, F)
    draw_model = bind(frames, 'njSimpleDrawModel', None, P)
    set_context = bind(frames, 'jp_queue_set_context', I, U, P)
    reset = bind(frames, 'jp_queue_reset_frame', I)
    count = bind(frames, 'jp_queue_committed_bytes', S, U)
    data = bind(frames, 'jp_queue_data', P, U)
    live = bind(frames, 'jp_frames_live_count', U)
    release = bind(frames, 'jp_frame_release', I, Q)
    frame_list = bind(frames, 'jp_frame_list', P, Q, U, P)
    queue_status = bind(frames, 'jp_queue_status', I)
    frame_status = bind(frames, 'jp_frames_status', I)
    init_video = bind(frames, 'jp_video_initialize', I, U, U, U, I)
    scope = catalog, span_count, scratch, len(scratch)
    sentinel = 0x5a5a5a
    called, nested = [], []
    checks = {}
    assert reset() == 0 and set_context(0, (U * 4)(0x8000000a, 0xe0800000, 0x20800000, 0)) == 0
    assert init_video(640, 480, 0xff000000, 1) == 0 and live() == 0
    texture = Runtime(frames._name)
    assert texture.init(8, 128, 1 << 20) == 0
    source = Info()
    surface = source.texsurface
    surface.Type, surface.BitDepth, surface.PixelFormat = 0x10000, 1, 1 << 27
    surface.nWidth = surface.nHeight = 8
    payload = b'\xe0\x07' * 64
    surface.TextureSize, surface.fSurfaceFlags = len(payload), 4
    assert texture.copy(C.byref(source), C.create_string_buffer(payload), len(payload)) == 0
    names = (Name * 1)()
    texture.setname(C.byref(names[0]), None, 1000, 0)
    texture.entry(field(names[0]), C.byref(source), 1000, 2, 0xffffffff)
    address = texture.resolve(names[0].texaddr)
    assert address and texture.status() == 0
    texture.param(address)
    word = Record.from_address(address).texparambuffer & 0x1fffff
    assert word and bind(frames, 'jp_frames_prepare_texture', I, U)(word) == 0

    @callback_type
    def emit(mode):
        called.append(mode)
        if mode == 3:
            result = Q(sentinel)
            nested.append((capture(*scope, emit, None, C.byref(result)), result.value))
        action_draw(C.byref(action), 0)
        if mode == 2:
            draw_model(1)
        return 91 if mode == 1 else 0

    def run(mode, expected_status=0):
        result = Q(sentinel)
        code = capture(*scope, emit, mode, C.byref(result))
        assert code == expected_status, (mode, code, expected_status)
        assert end() == 103
        if code:
            assert result.value == sentinel
        else:
            assert result.value and result.value != sentinel
        return result.value

    def retained_bytes(frame):
        size = S()
        address = frame_list(frame, 0, C.byref(size))
        assert address and size.value == 128
        return C.string_at(address, size.value)

    def empty():
        assert queue_status() == frame_status() == 0
        assert all(count(lane) == 0 for lane in range(5))

    first = run(3)
    assert nested == [(103, sentinel)]
    packet = retained_bytes(first)
    texture_list = List(names, 1)
    texture.release_list(C.byref(texture_list))
    assert texture.status() == 0 and texture.live() == 0
    size = S()
    view = bind(frames, 'jp_frame_surface', P, Q, U, P)(first, word, C.byref(size))
    assert view and size.value == len(payload) and C.string_at(view, size.value) == payload
    empty()
    checks['nested_capture_rejected'] = True
    checks['prepared_texture_survived_live_release'] = True
    for mode, expected_status, label in ((1, 91, 'callback_error'), (2, 104, 'unregistered_model')):
        run(mode, expected_status)
        empty()
        assert live() == 1 and retained_bytes(first) == packet
        checks[label] = expected_status

    assert begin(*scope) == 0
    action_draw(C.byref(action), 0)
    assert end() == 0
    queued = C.string_at(data(0), count(0))
    callback_count = len(called)
    run(None, 103)
    assert len(called) == callback_count and C.string_at(data(0), count(0)) == queued
    assert reset() == 0
    checks['earlier_recording_preserved'] = True

    extra = [run(None) for _ in range(3)]
    assert live() == 4
    run(None, 3)  # JP_FRAME_CAPACITY
    empty()
    assert live() == 4 and retained_bytes(first) == packet
    for frame in extra:
        assert release(frame) == 0
    assert release(run(None)) == 0 and live() == 1
    checks['capacity_failure_and_retry'] = True

    # A retained frame can render after its scene inputs have been edited.
    old_x = model.points[0].x
    model.points[0].x = 10000
    try:
        assert retained_bytes(first) == packet
        with ExitStack() as cleanup:
            gpu = GPU(renderer)
            cleanup.callback(gpu.close, gpu.handle)
            decoder = Decoder(renderer)
            handle = bind(C.WinDLL('kernel32'), 'GetModuleHandleW', P, LPCWSTR)
            assert handle('jp_native_frames.dll') == frames._handle
            address, packet_failure = P(), PacketFailure()
            assert decoder.frame(first, 64 << 20, C.byref(address), C.byref(packet_failure)) == 0
            cleanup.callback(decoder.destroy, address)
            plan = Plan.from_address(address.value)
            assert plan.triangle_count == 1
            window, failure = P(), Failure()
            width, height = 320, 240
            assert bind(gpu.lib, 'jp_window_open', I, P, U, U, I, P, P)(
                gpu.handle, width, height, 1, C.byref(window), C.byref(failure)) == 0
            cleanup.callback(bind(gpu.lib, 'jp_window_close', None, P), window)
            assert bind(gpu.lib, 'jp_window_pump', I, P)(window) == 1
            config, report = Config.make(width, height, textures=0), Report()
            config.logical_width, config.logical_height = 640, 480
            config.clear_rgba[:] = (0, 0, 0, 1)
            draw = bind(gpu.lib, 'jp_window_render_configured_frame', I, P, Q, P, P, P)
            assert draw(window, first, C.byref(config), C.byref(report), C.byref(failure)) == 0
            assert report.triangles == report.draw_calls == 1
            assert report.shader_texture_bindings == report.shader_sampler_bindings == report.texture_uploads == 0
            buffer = C.create_string_buffer(width * height * 4)
            assert bind(gpu.lib, 'jp_window_readback', I, P, P, S, P)(
                window, buffer, len(buffer), C.byref(failure)) == 0
            image = buffer.raw
            compared = colored = 0
            for y in range(0, height, 2):
                for x in range(0, width, 2):
                    want, edge = expected(plan, config, x, y, {})
                    if edge:
                        continue
                    offset = (y * width + x) * 4
                    got = image[offset:offset + 4]
                    assert max(abs(a - b) for a, b in zip(got, want)) <= 2, (x, y, got, want)
                    compared += 1
                    colored += any(got[:3])
            assert compared > 19000 and colored > 25
            assert bind(gpu.lib, 'jp_window_present', I, P, U, P)(window, 0, C.byref(failure)) == 0
            assert bind(gpu.lib, 'jp_window_presented', Q, P)(window) == 1
            screenshot = output / 'scoped-action-frame.png'
            png(screenshot, width, height, image)
    finally:
        model.points[0].x = old_x
        assert release(first) == 0 and live() == 0
        assert bind(frames, 'jp_frames_orphaned_bytes', S)() == 0
        texture.shutdown()
    return dict(checks=checks, retained_frame_after_source_mutation=True, native_presents=1,
                compared_pixels=compared, colored_samples=colored, screenshot_sha256=sha(screenshot),
                renderer_sha256=sha(renderer), verifier_sha256=sha(Path(__file__)))
