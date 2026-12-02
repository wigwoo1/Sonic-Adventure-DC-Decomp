"""Check opt-in immutable scene-texture reuse with actual Direct3D frames."""

import argparse
import ctypes as C
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from hd_texture_catalog import FrameTextures, Replacement, SURFACE_MASK
from native_texture_test_support import Runtime
from verify_hd_texture_catalog import capture_relocated_frame
import verify_native_texture_quality as fixture


class Stats(C.Structure):
    _fields_ = [('hits', fixture.Q), ('misses', fixture.Q), ('payload_bytes', fixture.S),
                ('entries', fixture.U)]


def verify(workspace, build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'texture_cache_base_sha256' in proof
    output.mkdir()
    runtime = Runtime(Path(proof['frames_DLL']))
    reader = FrameTextures(Path(proof['DLL']), runtime.dll)
    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U
    header = None
    evidence = {}

    def probe_bind(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_queue_set_context':
            def remember(index, words):
                nonlocal header
                header = words[2], words[3]
                return original(index, words)
            return remember
        if name != 'jp_window_render_texture_quality':
            return original

        hd_draw = bind(lib, 'jp_window_render_hd_textures', I, P, Q, P, U, U, U, U, I, P, S, P, P, P, P, P)
        set_cache = bind(lib, 'jp_window_set_texture_cache', I, P, S)
        get_stats = bind(lib, 'jp_window_texture_cache_stats', I, P, C.POINTER(Stats))
        read = bind(lib, 'jp_window_readback', I, P, P, S, P)

        def probe(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure):
            if evidence:
                return original(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure)

            area, details, texels, replacements = (U * 4)(), fixture.Report(), Q(), U()

            def draw(frame_id=frame, quality=100, hd=None):
                result = hd_draw(window, frame_id, settings, aw, ah, render, quality, int(hd is not None),
                                 C.byref(hd) if hd is not None else None, int(hd is not None), area,
                                 C.byref(details), C.byref(texels), C.byref(replacements), failure)
                assert result == 0
                return texels.value

            def stats():
                data = Stats()
                assert get_stats(window, C.byref(data)) == 0
                return data

            def pixels():
                buffer = C.create_string_buffer(area[2] * area[3] * 4)
                assert read(window, buffer, len(buffer), failure) == 0
                return buffer.raw

            assert set_cache(window, 1 << 20) == 0
            assert draw() == 85
            first_image = pixels()
            first_payload = stats().payload_bytes
            assert first_payload > 0 and stats().entries == 1
            assert draw() == 0 and pixels() == first_image and stats().hits == 1

            tsp, tcw = header
            size = S()
            pointer = reader.surface(frame, tcw & SURFACE_MASK, C.byref(size))
            assert pointer and size.value
            relocated, relocated_tcw = capture_relocated_frame(runtime, C.string_at(pointer, size.value), tsp)
            try:
                assert (tcw & SURFACE_MASK) != (relocated_tcw & SURFACE_MASK)
                assert draw(relocated) == 0 and pixels() == first_image and stats().hits == 2

                rgba = C.create_string_buffer(b'\x33\xa7\x89\xff' * 256)
                replacement = Replacement(relocated_tcw & SURFACE_MASK, 16, 16, C.cast(rgba, P), 1024)
                assert draw(relocated, hd=replacement) == 341 and replacements.value == 1
                hd_image = pixels()
                assert draw(relocated, hd=replacement) == 0 and pixels() == hd_image and stats().hits == 3
                C.memmove(rgba, b'\xa2\x6a\xcf\xff' * 256, 1024)
                assert draw(relocated, hd=replacement) == 341 and pixels() != hd_image
                before_off = stats()
                assert draw(relocated, quality=0, hd=replacement) == 0
                assert details.shader_texture_bindings == details.shader_sampler_bindings == 0
                assert stats().hits == before_off.hits and stats().misses == before_off.misses
                assert pixels() == b'\x00\xff\x00\xff' * area[2] * area[3]
            finally:
                assert bind(runtime.dll, 'jp_frame_release', I, Q)(relocated) == 0

            assert set_cache(window, first_payload) == 0
            assert draw() == 85 and stats().entries == 1
            assert draw(quality=75) == 46 and stats().entries == 1
            assert stats().payload_bytes <= first_payload
            assert draw() == 85 and stats().misses == 3 and pixels() == first_image
            evidence.update(original_texels_first=85, original_texels_repeat=0,
                            cross_frame_reused=True, hd_texels_first=341, hd_texels_repeat=0,
                            changed_hd_pixels_uploaded=True, texture_off_bypassed_cache=True,
                            cache_budget=first_payload, cache_eviction_verified=True)
            assert set_cache(window, 0) == 0 and stats().entries == stats().payload_bytes == 0
            return original(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure)

        return probe

    with patch.object(fixture, 'bind', probe_bind):
        fixture.verify(workspace, build, output / 'texture-regression')
    assert evidence
    evidence.update(manifest_sha256=sha(manifest), verifier_sha256=sha(Path(__file__).resolve()),
                    regression_report_sha256=sha(output / 'texture-regression/verification.json'), playable=False)
    report = json.dumps(evidence, indent=2)
    (output / 'verification.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
