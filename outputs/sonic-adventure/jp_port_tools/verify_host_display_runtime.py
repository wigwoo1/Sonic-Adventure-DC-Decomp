"""Exercise the Windows display runtime with saved settings and a local HD asset."""

import argparse
import ctypes as C
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from hd_texture_catalog import FrameTextures, TextureCatalog
from host_display_panel import Settings, SettingsStore
from host_display_runtime import DisplayRuntime
from native_texture_test_support import Runtime
from verify_hd_texture_catalog import capture_textured_frame
from verify_native_gpu import png
import verify_native_texture_quality as fixture


def verify_texture_capture(display, reader, frame, config, header, proof, output):
    from supir_texture_bridge import read_job

    tsp, tcw = header
    size = C.c_size_t()
    source = reader.surface(frame, tcw & 0x1fffff, C.byref(size))
    assert source and size.value == 176
    original = C.string_at(source, size.value)
    green = original[:48] + b'\xe0\x07' * 64
    frames = Runtime(Path(proof['frames_DLL']))
    captured, words = capture_textured_frame(frames, (original, green, original), tsp)
    release = fixture.bind(frames.dll, 'jp_frame_release', fixture.I, fixture.Q)
    assert len(set(words)) == 3
    jobs = output / 'texture-jobs'
    try:
        assert display.settings.texture_percent == 0
        records = display.capture_texture_jobs(captured, config, jobs)
        assert len(records) == 2 and all(row['status'] == 'exported' for row in records), records
        assert sorted(len(row['bindings']) for row in records) == [1, 2]
        assert {binding['tcw'] for row in records for binding in row['bindings']} == set(words)
        colors = {read_job(Path(row['job']))[2].getpixel((0, 0)) for row in records}
        assert colors == {(255, 0, 0, 255), (0, 255, 0, 255)}
        mixed_catalog = TextureCatalog(output / 'mixed-catalog')
        retained = reader.identify(captured, tsp, words[0])
        broken = reader.identify(captured, tsp, words[1])
        mixed_catalog.install(retained, 16, 16, b'\x92\x63\xdb\xff' * (16 * 16))
        mixed_catalog.path(broken).write_bytes(b'invalid')
        mixed = reader.collect_with_fallbacks(captured, mixed_catalog, config.budget)
        assert {entry.surface_word for entry in mixed.entries} == {word & 0x1fffff for word in words[::2]}
        assert [(item.reason, item.identity) for item in mixed.fallbacks] == [('invalid', broken.sha256)]
        files = {path: sha(path) for path in jobs.glob('*/*')}
        relocated = display.capture_texture_jobs(frame, config, jobs)
        assert len(relocated) == 1 and relocated[0]['status'] == 'reused'
        assert all(row['status'] == 'reused' for row in display.capture_texture_jobs(captured, config, jobs))
        assert all(row['status'] == 'failed' for row in display.capture_texture_jobs(captured, config, jobs, scale=3))
        assert {path: sha(path) for path in jobs.glob('*/*')} == files
    finally:
        assert release(captured) == 0
    try:
        display.capture_texture_jobs(captured, config, jobs)
    except ValueError:
        assert {path: sha(path) for path in jobs.glob('*/*')} == files
    else:
        raise AssertionError('A released frame was accepted for texture export')
    return dict(texture_bindings=3, unique_jobs=2, relocated_frame_reused=True,
                texture_off_capture_verified=True, changed_scale_rejected=True,
                valid_replacements_survived_corrupt_neighbor=True,
                released_frame_rejected=True,
                original_job_files_sha256={str(path.relative_to(jobs)): digest for path, digest in files.items()})


def verify_fallbacks(runtime, frame, config, catalog, identity, read, output):
    failure = fixture.Failure()
    native_draw = runtime.draw
    settings = Settings(320, 240, 50, 120, 16, 9, 75, 1)
    runtime.apply(Settings(320, 240, 50, 120, 16, 9, 75, 0))
    original = runtime.render(frame, config)

    def pixels():
        data = C.create_string_buffer(320 * 240 * 4)
        assert read(runtime.window, data, len(data), C.byref(failure)) == 0
        return data.raw

    original_pixels = pixels()
    runtime.apply(settings)
    path = catalog.path(identity)
    valid = path.read_bytes()
    reduced = fixture.Config.from_buffer_copy(config)
    reduced.budget = max(512 * 512 * 4, original.report.accounted_payload_bytes + 256 * 1024)
    checks = []

    def check(reason, active_config, attempts):
        runtime.apply(settings)
        with patch.object(runtime, 'draw', wraps=native_draw) as draw:
            rendered = runtime.render(frame, active_config)
            assert draw.call_count == attempts, reason
            assert rendered.hd_uploads == 0 and rendered.uploaded_texels == original.uploaded_texels, reason
            assert [item.reason for item in rendered.hd_fallbacks] == [reason], rendered.hd_fallbacks
            assert pixels() == original_pixels and runtime.settings.hd_textures == 1, reason
            assert runtime.render(frame, active_config).hd_fallbacks == rendered.hd_fallbacks
            assert draw.call_count == attempts + 1, reason
        checks.append(reason)

    try:
        runtime.catalog = TextureCatalog(output / 'missing-catalog')
        check('missing', config, 1)
        runtime.catalog = catalog
        path.write_bytes(valid[:-1])
        check('invalid', config, 1)
        catalog.install(identity, 1024, 1024, b'\x92\x63\xdb\xff' * (1024 * 1024))
        check('budget', reduced, 1)
        catalog.install(identity, 512, 512, b'\x92\x63\xdb\xff' * (512 * 512))
        check('render-budget', reduced, 2)
        preview = output / 'original-texture-fallback.png'
        png(preview, 320, 240, pixels())
    finally:
        runtime.catalog = catalog
        path.write_bytes(valid)
        runtime.apply(settings)

    restored = runtime.render(frame, config)
    assert restored.hd_uploads == 1 and not restored.hd_fallbacks and pixels() != original_pixels
    return dict(original_pixels_matched=checks, original_texture_uploads=original.uploaded_texels,
                restored_hd_uploads=restored.hd_uploads, preview_sha256=sha(preview))


def verify(workspace, build, output, compiler, capture_jobs=False, fallback_checks=False):
    output.mkdir()
    native = workspace / 'outputs/sonic-adventure/native'
    sources = [native / name for name in ('host_display_settings_win32.c', 'host_frame_timing.c',
                                         'host_frame_timing_win32.c')]
    symbols = ['host_display_settings_' + operation for operation in ('defaults', 'read', 'write')]
    symbols += ['host_frame_timing_win32_' + operation for operation in ('open', 'close', 'next', 'rebase')]
    symbols.append('host_frame_timing_set_fps')
    settings_dll = output / 'host_display_runtime_settings.dll'
    subprocess.run([str(compiler), '-std=c17', '-shared', '-O2', '-Wall', '-Wextra', '-Werror',
                    '-fuse-ld=lld', *map(str, sources), '-Wl,user32.lib',
                    *('-Wl,/export:' + symbol for symbol in symbols), '-o', str(settings_dll)], check=True)

    proof = json.loads((build / 'build_verification.json').read_bytes())
    assert 'hd_textures_base_sha256' in proof
    renderer = Path(proof['DLL'])
    frame_lib = C.CDLL(proof['frames_DLL'])
    catalog = TextureCatalog(output / 'catalog')
    store = SettingsStore(settings_dll, output / 'display-settings.bin')
    source_header = None
    results = []
    capture_proof = None
    fallback_proof = None
    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U

    def with_runtime(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_queue_set_context':
            def remember(index, header):
                nonlocal source_header
                source_header = header[2], header[3]
                return original(index, header)
            return remember
        if name != 'jp_window_render_texture_quality':
            return original

        size = bind(lib, 'jp_window_size', I, P, P, P)
        resize = bind(lib, 'jp_window_resize', I, P, U, U, P)
        read = bind(lib, 'jp_window_readback', I, P, P, S, P)
        count = bind(lib, 'jp_window_presented', Q, P)
        post_quit = bind(C.WinDLL('user32'), 'PostQuitMessage', None, I)

        def probe(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure):
            nonlocal capture_proof, fallback_proof
            if not results:
                reader = FrameTextures(renderer, frame_lib)
                identity = reader.identify(frame, *source_header)
                assert identity is not None
                purple = b'\x92\x63\xdb\xff'
                catalog.install(identity, 16, 16, purple * (16 * 16))
                config = fixture.Config.from_buffer_copy(C.cast(settings, C.POINTER(fixture.Config)).contents)
                original_width, original_height = U(), U()
                assert size(window, C.byref(original_width), C.byref(original_height)) == 0
                assert store.save(Settings(320, 240, 50, 120, 16, 9, 75, 1)) == 0
                try:
                    with DisplayRuntime(window, renderer, frame_lib, store, 60, catalog) as runtime:
                        if fallback_checks:
                            fallback_proof = verify_fallbacks(runtime, frame, config, catalog, identity, read, output)
                            assert runtime.clock_rebase(C.byref(runtime.clock))
                        for mode in ('HD', 'Off'):
                            if mode == 'Off':
                                prior = runtime.clock.timing.simulation_phase
                                assert store.save(Settings(321, 180, 75, 240, 4, 3, 0, 1)) == 0
                                runtime.reload()
                                assert runtime.clock.timing.simulation_phase == prior
                            before = count(window)
                            ticks = 0
                            acquired = 0
                            last = None
                            deadline = time.monotonic() + 5

                            def advance(steps):
                                nonlocal ticks
                                ticks += steps

                            def acquire():
                                nonlocal acquired
                                acquired += 1
                                return frame

                            intervals = 0
                            while ticks < 15 or last is None:
                                assert time.monotonic() < deadline
                                batch, presentation = runtime.step(advance, acquire, config)
                                intervals += batch.presentation_intervals
                                if presentation is not None:
                                    last = presentation
                            assert ticks >= 15 and 0 < acquired == count(window) - before <= intervals
                            assert runtime.clock.timing.presentation_hz == (120 if mode == 'HD' else 240)
                            assert last.content == ((0, 30, 320, 180) if mode == 'HD' else (40, 0, 240, 180))
                            assert (last.report.width, last.report.height) == ((160, 90) if mode == 'HD' else (180, 135))
                            # 75% of the 16x16 HD replacement has 12x12, 6x6, 3x3, 1x1 mips.
                            assert (last.uploaded_texels, last.hd_uploads) == ((190, 1) if mode == 'HD' else (0, 0))
                            assert not last.hd_fallbacks

                            runtime.render(frame, config)
                            w, h = runtime.settings.output_width, runtime.settings.output_height
                            pixels = C.create_string_buffer(w * h * 4)
                            assert read(window, pixels, len(pixels), failure) == 0
                            sample = ((h // 2) * w + w // 2) * 4
                            expected = purple if mode == 'HD' else b'\x00\xff\x00\xff'
                            assert pixels.raw[sample:sample + 4] == expected
                            assert pixels.raw[:4] == b'\x00\x00\x00\xff'
                            preview = output / f'saved-{mode.lower()}-backbuffer.png'
                            png(preview, w, h, pixels.raw)
                            results.append(dict(mode=mode, frame_rate=runtime.settings.fps,
                                                simulation_steps=ticks, dxgi_presents=acquired,
                                                content_rect=last.content, render_size=[last.report.width, last.report.height],
                                                uploaded_texels=last.uploaded_texels,
                                                screenshot_sha256=sha(preview)))

                        if capture_jobs:
                            capture_proof = verify_texture_capture(runtime, reader, frame, config,
                                                                   source_header, proof, output)
                        post_quit(56)
                        assert runtime.next_batch() is None
                        message = wintypes.MSG()
                        assert runtime.peek(C.byref(message), None, 0x12, 0x12, 1) and message.wParam == 56
                finally:
                    assert resize(window, original_width.value, original_height.value, failure) == 0
            return original(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure)

        return probe

    with patch.object(fixture, 'bind', with_runtime):
        fixture.verify(workspace, build, output / 'texture-regression')
    assert len(results) == 2
    result = dict(results=results, preserves_simulation_phase_on_reload=True, preserves_quit_message=True,
                  renderer_manifest_sha256=sha(build / 'build_verification.json'),
                  settings_dll_sha256=sha(settings_dll),
                  runtime_sha256=sha(Path(__file__).with_name('host_display_runtime.py')),
                  verifier_sha256=sha(Path(__file__)),
                  texture_regression_sha256=sha(output / 'texture-regression/verification.json'), playable=False)
    if capture_jobs:
        assert capture_proof
        result['texture_job_capture'] = capture_proof
    if fallback_checks:
        assert fallback_proof
        result['hd_fallback'] = fallback_proof
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output', 'compiler'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--capture-jobs', action='store_true')
    parser.add_argument('--fallback-checks', action='store_true')
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve(), args.compiler.resolve(),
           capture_jobs=args.capture_jobs, fallback_checks=args.fallback_checks)
