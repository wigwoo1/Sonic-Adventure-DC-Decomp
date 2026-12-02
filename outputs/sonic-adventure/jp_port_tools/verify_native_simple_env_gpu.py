"""Render bounded Simple environment geometry with synthetic meshes and textures."""

import argparse
from contextlib import ExitStack
import ctypes as C
from ctypes.wintypes import LPCWSTR
import json
from pathlib import Path
import struct

from native_gpu_test_support import Config, Failure, GPU, Report, I, P, Q, S, U
from native_packet_test_support import Decoder, Plan, bind
from verify_native_gpu import expected, png, sha
from verify_native_simple_env_polygons import verify as verify_polygons
from verify_native_simple_env_strips import verify as verify_strips
from verify_native_texels import positions


def verify(build, renderer_build, output, *, strips=False):
    renderer_manifest = renderer_build / 'build_verification.json'
    renderer_proof = json.loads(renderer_manifest.read_bytes())
    renderer = Path(renderer_proof['DLL'])
    assert sha(renderer) == renderer_proof['DLL_sha256']
    assert 'window_waitable_base_sha256' in renderer_proof
    frames_manifest = build / 'build_verification.json'
    frames_proof = json.loads(frames_manifest.read_bytes())
    assert ('simple_env_strips' if strips else 'simple_env_polygons') in frames_proof
    output.mkdir()
    cases = {}
    window = P()
    width, height = 160, 120
    pixels = C.create_string_buffer(width * height * 4)
    failure = Failure()
    palette = (0xf800, 0x07e0, 0x001f, 0xffe0, 0xf81f, 0x07ff)
    texels = [palette[(x + 2 * y + x // 3) % len(palette)] if strips else 0x07e0
              for y in range(8) for x in range(8)]
    payload = struct.pack('<64H', *(texels[y * 8 + x] for x, y in positions(8, 8)))
    texture = (8, 8, [[float(bool(word & mask)) for mask in (0xf800, 0x07e0, 0x001f)] + [1.0]
                      for word in texels])
    capture_cases = ('unlit_continuous', 'smooth_near', 'flat_near') if strips else (
        'unlit_quad', 'smooth_quad_clipped', 'flat_pentagon')
    result = Report()
    gpu = None

    with ExitStack() as cleanup:
        def check_frame(frames, name, lane, packet, identity, *, retained=None):
            # The renderer's imported frame API must resolve to this same frame owner.
            nonlocal gpu
            if gpu is None:
                gpu = GPU(renderer)
                cleanup.callback(gpu.close, gpu.handle)
                handle = bind(C.WinDLL('kernel32'), 'GetModuleHandleW', P, LPCWSTR)
                assert handle('jp_native_frames.dll') == frames._handle
                assert bind(gpu.lib, 'jp_window_open', I, P, U, U, I, P, P)(
                    gpu.handle, width, height, 1, C.byref(window), C.byref(failure)) == 0
                cleanup.callback(bind(gpu.lib, 'jp_window_close', None, P), window)
            decoder = Decoder(renderer)
            draw = bind(gpu.lib, 'jp_window_render_configured_frame', I, P, Q, P, P, P)
            pump = bind(gpu.lib, 'jp_window_pump', I, P)
            read = bind(gpu.lib, 'jp_window_readback', I, P, P, S, P)
            present = bind(gpu.lib, 'jp_window_present', I, P, U, P)
            release = bind(frames, 'jp_frame_release', I, Q)
            live = bind(frames, 'jp_frames_live_count', U)
            handle = Q(retained or 0)
            if retained is None:
                assert live() == 0
                status = bind(frames, 'jp_frames_submit', I, P)(C.byref(handle))
                assert status == 0 and handle.value, (name, 'retained frame', status)
            try:
                lists = [b''] * 5
                lists[lane] = packet
                status, address, error = decoder.raw(lists)
                assert status == 0, (name, status, error.offset)
                try:
                    plan = Plan.from_address(address.value)
                    cases[name] = []
                    for textures in (1, 0):
                        config = Config.make(width, height, textures=textures)
                        config.logical_width, config.logical_height = 640, 480
                        config.clear_rgba[:] = (0, 0, 0, 1)
                        config.flat_color_vertex = 2
                        assert pump(window) == 1
                        status = draw(window, handle.value, C.byref(config), C.byref(result), C.byref(failure))
                        assert status == 0, (name, textures, status, failure.batch, failure.hresult)
                        assert result.triangles == plan.triangle_count and result.draw_calls > 0
                        if name.endswith('_continuous'):
                            assert result.triangles == 2
                        assert result.shader_texture_bindings == result.shader_sampler_bindings == textures
                        assert result.texture_uploads == textures and result.decoded_texels == 64 * textures
                        assert read(window, pixels, len(pixels), C.byref(failure)) == 0
                        raw = pixels.raw
                        compared = colored = 0
                        sampled_colors = set()
                        for y in range(0, height, 2):
                            for x in range(0, width, 2):
                                want, edge = expected(plan, config, x, y, {identity: texture})
                                if edge:
                                    continue
                                offset = (y * width + x) * 4
                                got = raw[offset:offset + 4]
                                assert max(abs(a - b) for a, b in zip(got, want)) <= 2, (
                                    name, textures, x, y, tuple(got), tuple(want))
                                compared += 1
                                colored += any(got[:3])
                                if any(got[:3]):
                                    sampled_colors.add(got[:3])
                        assert compared > 4000 and colored > 25, (name, textures, compared, colored)
                        if strips and textures:
                            assert len(sampled_colors) >= 3, (name, sampled_colors)
                        assert present(window, 0, C.byref(failure)) == 0
                        row = dict(textures_enabled=bool(textures), triangles=result.triangles,
                                   pixels_compared=compared, colored_samples=colored,
                                   distinct_nonblack_rgb_samples=len(sampled_colors),
                                   decoded_texels=result.decoded_texels, texture_uploads=result.texture_uploads,
                                   shader_texture_bindings=result.shader_texture_bindings,
                                   shader_sampler_bindings=result.shader_sampler_bindings)
                        if name in capture_cases:
                            capture = output / f'{name}-textures-{textures}.png'
                            png(capture, width, height, raw)
                            row['capture_sha256'] = sha(capture)
                        cases[name].append(row)
                finally:
                    decoder.destroy(address)
            finally:
                if retained is None:
                    assert release(handle.value) == 0 and live() == 0

        packet_report = output / 'packets.json'
        verify_packets = verify_strips if strips else verify_polygons
        verify_packets(build, packet_report, check_frame=check_frame, payload=payload)
        total = bind(gpu.lib, 'jp_window_presented', Q, P)(window)
        assert total == 2 * len(cases) == (18 if strips else 24)
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                 actual_GPU_present=True, presents=total, cases=cases, frame_owner_handle_matched=True,
                 packet_evidence_sha256=sha(packet_report), frames_sha256=frames_proof['frames_DLL_sha256'],
                 renderer_sha256=sha(renderer), frames_manifest_sha256=sha(frames_manifest),
                 renderer_manifest_sha256=sha(renderer_manifest), verifier_sha256=sha(Path(__file__)),
                 fixture_source_sha256=sha(Path(__file__).with_name(
                     'verify_native_simple_env_strips.py' if strips else 'verify_native_simple_env_polygons.py')),
                 geometry='strips' if strips else 'quads_and_ngons', texture_pattern='asymmetric' if strips else 'solid')
    (output / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    print(f'Passed {total} native window presents across {len(cases)} environment geometry cases.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'renderer-build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--strips', action='store_true', help='verify retained environment strips')
    args = parser.parse_args()
    verify(args.build.resolve(), args.renderer_build.resolve(), args.output.resolve(), strips=args.strips)
