"""Exercise opt-in GPU replacement with an original striped RGBA8 texture."""

import argparse
import ctypes as C
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from native_gpu_test_support import Failure, Report
from verify_native_gpu import png
import verify_native_texture_quality as fixture


class Replacement(C.Structure):
    _fields_ = [('surface_word', fixture.U), ('width', fixture.U), ('height', fixture.U),
                ('rgba', fixture.P), ('bytes', fixture.S)]


def verify(workspace, build, output):
    manifest = build / 'build_verification.json'
    assert 'hd_textures_base_sha256' in json.loads(manifest.read_bytes())
    output.mkdir()
    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U
    surface_word = None
    results = []

    def with_hd(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_frames_prepare_texture':
            def remember(word):
                nonlocal surface_word
                surface_word = word
                return original(word)
            return remember
        if name != 'jp_window_render_texture_quality':
            return original

        hd_draw = bind(lib, 'jp_window_render_hd_textures', I, P, Q, P, U, U, U, U, I, P, S, P, P, P, P, P)
        read = bind(lib, 'jp_window_readback', I, P, P, S, P)
        present = bind(lib, 'jp_window_present', I, P, U, P)

        def probe(window, frame, config, aw, ah, render, percent, rect, report, uploaded, failure):
            if results:
                return original(window, frame, config, aw, ah, render, percent, rect, report, uploaded, failure)

            assert surface_word is not None and percent == 100
            rc = original(window, frame, config, aw, ah, render, percent, rect, report, uploaded, failure)
            assert rc == 0
            display_width, display_height = C.cast(rect, C.POINTER(U * 4)).contents[2:4]
            buffer = C.create_string_buffer(display_width * display_height * 4)
            error = Failure()
            assert read(window, buffer, len(buffer), C.byref(error)) == 0
            original_rgba = buffer.raw
            teal, gold = b'\x18\xb8\xa0\xff', b'\xf3\xb2\x2c\xff'
            image = C.create_string_buffer((teal * 8 + gold * 8) * 16)
            replacement = Replacement(surface_word, 16, 16, C.cast(image, P), 16 * 16 * 4)
            missing = Replacement(surface_word ^ 1, 16, 16, C.cast(image, P), replacement.bytes)
            short = Replacement(surface_word, 16, 16, C.cast(image, P), replacement.bytes - 1)
            wrong_aspect = Replacement(surface_word, 16, 8, C.cast(image, P), 16 * 8 * 4)
            duplicate = (Replacement * 2)(replacement, replacement)
            area, details, texels, used = (U * 4)(), Report(), Q(), U()

            def run(enabled, quality, entries, count=1):
                return hd_draw(window, frame, config, aw, ah, render, quality, enabled, entries, count,
                               area, C.byref(details), C.byref(texels), C.byref(used), C.byref(error))

            stripe = (teal * (display_width // 2) + gold * (display_width // 2)) * display_height
            cases = ((0, 100, short, 85, 0, original_rgba),
                     (1, 100, missing, 85, 0, original_rgba),
                     (1, 100, replacement, 341, 1, stripe),
                     (1, 50, replacement, 85, 1, stripe),
                     (1, 0, short, 0, 0, b'\x00\xff\x00\xff' * display_width * display_height))
            for enabled, quality, entry, expected_texels, replacements, expected_pixels in cases:
                rc = run(enabled, quality, C.byref(entry))
                assert rc == 0, (enabled, quality, rc, error.hresult)
                assert (texels.value, used.value) == (expected_texels, replacements)
                if replacements or quality == 0:
                    assert details.decoded_texels == 0
                assert read(window, buffer, len(buffer), C.byref(error)) == 0 and buffer.raw == expected_pixels
                assert present(window, 0, C.byref(error)) == 0
                if quality == 100 and replacements:
                    png(output / 'hd-replacement-backbuffer.png', display_width, display_height, buffer.raw)
                results.append(dict(hd_enabled=bool(enabled), quality=quality,
                                    replacement_uploads=used.value, uploaded_texels=texels.value))

            prior = (bytes(details), tuple(area), texels.value, used.value)
            for entry, count, status in ((C.byref(short), 1, 1), (duplicate, 2, 1),
                                         (C.byref(wrong_aspect), 1, 6)):
                assert run(1, 100, entry, count) == status
                assert prior == (bytes(details), tuple(area), texels.value, used.value)
            return original(window, frame, config, aw, ah, render, percent, rect, report, uploaded, failure)

        return probe

    with patch.object(fixture, 'bind', with_hd):
        fixture.verify(workspace, build, output / 'original-texture-regression')
    assert len(results) == 5
    result = dict(cases=results, invalid_entries_rejected=3,
                  preview_sha256=sha(output / 'hd-replacement-backbuffer.png'),
                  original_texture_regression_sha256=sha(output / 'original-texture-regression/verification.json'),
                  manifest_sha256=sha(manifest), verifier_sha256=sha(Path(__file__).resolve()),
                  synthetic_rgba_replacement=True, supir_verified=False, playable=False)
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
