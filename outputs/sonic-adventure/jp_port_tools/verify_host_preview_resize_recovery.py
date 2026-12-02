"""Check a rejected resize's rollback with a real DirectX preview window."""

import argparse
import ctypes as C
import json
from pathlib import Path

from build_native_aspect_window import sha
from hd_texture_catalog import TextureCatalog
from host_display_panel import Settings, SettingsStore
from host_display_preview import RESTORE_WINDOW_FLAGS, SettingsWatch, open_display
from host_windows_input import preview_window_handle
from native_gpu_test_support import Config, Failure
from verify_native_texture_quality import checkerboard_frame


def verify(build, settings_dll, output):
    output.mkdir()
    manifest = json.loads((build / 'build_verification.json').read_bytes())
    renderer, frames = Path(manifest['DLL']), Path(manifest['frames_DLL'])
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    assert store.save(Settings(320, 240, 75, 60, 4, 3, 100, 0)) == 0
    watcher = SettingsWatch(settings)
    with (checkerboard_frame(frames) as (source, frame),
          open_display(renderer, source.dll, store, TextureCatalog(output / 'catalog')) as session):
        display, _ = session
        watcher.hwnd = preview_window_handle()
        original_bounds = watcher.window_bounds()
        initial = display.render(frame.value, Config.make())
        original_resize = display.resize
        attempts = []

        def reject_after_window_change(_window, width, height, failure):
            attempts.append((width, height))
            left, top, window_w, window_h = original_bounds
            assert watcher.set_pos(watcher.hwnd, None, left, top, window_w + 20, window_h + 20,
                                   RESTORE_WINDOW_FLAGS)
            assert watcher.window_bounds() != original_bounds
            C.cast(failure, C.POINTER(Failure)).contents.hresult = -2147024882
            return 6

        display.resize = reject_after_window_change
        try:
            assert store.save(Settings(640, 480, 25, 240, 16, 9, 0, 0)) == 0
            rejected_hash = sha(settings)
            watcher.poll(display)
            assert watcher.rejected_resizes == 1 and watcher.reloads == 0
            assert watcher.window_bounds() == original_bounds and sha(settings) == rejected_hash
            watcher.next_check = 0
            watcher.poll(display)
            assert attempts == [(640, 480)]
            preserved = display.render(frame.value, Config.make())
            assert preserved.content == initial.content
            assert preserved.report.width == initial.report.width == 240
            assert preserved.report.height == initial.report.height == 180
            assert display.settings.fps == 60 and preserved.report.shader_texture_bindings > 0
        finally:
            display.resize = original_resize

        assert store.save(Settings(640, 480, 25, 120, 4, 3, 0, 0)) == 0
        watcher.next_check = 0
        watcher.poll(display)
        assert watcher.reloads == watcher.rejected_resizes == 1
        accepted = display.render(frame.value, Config.make())
        assert accepted.content == (0, 0, 640, 480)
        assert (accepted.report.width, accepted.report.height) == (160, 120)
        assert watcher.window_bounds() != original_bounds and display.settings.fps == 120
        assert accepted.report.shader_texture_bindings == accepted.report.shader_sampler_bindings == 0
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                 simulated_resize_failure_after_real_window_resize=True, bounds_restored=True,
                 render_size_after_rejection=[240, 180], render_size_after_valid_save=[160, 120],
                 rejected_save_preserved=True, same_revision_only_attempted_once=True,
                 actual_device_loss_tested=False, renderer_sha256=sha(renderer),
                 launcher_sha256=sha(Path(__file__).with_name('host_display_preview.py')),
                 runtime_sha256=sha(Path(__file__).with_name('host_display_runtime.py')),
                 verifier_sha256=sha(Path(__file__)))
    report = json.dumps(proof, indent=2) + '\n'
    (output / 'verification.json').write_text(report, encoding='utf-8')
    print(report, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'settings-dll', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.build.resolve(), args.settings_dll.resolve(), args.output.resolve())
