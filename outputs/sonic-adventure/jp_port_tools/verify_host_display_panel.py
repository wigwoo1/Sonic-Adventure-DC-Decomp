"""Exercise the Windows panel's real control callbacks and save/reopen workflow."""

import argparse
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import time
import tkinter as tk
from unittest.mock import patch

from build_native_aspect_window import sha
from host_display_panel import DisplayPanel, SettingsStore, preview_command
from host_preview_build import read_manifest


def capture(window, path):
    window.attributes('-topmost', True)
    window.lift()
    window.update()
    x, y = window.winfo_rootx(), window.winfo_rooty()
    width, height = window.winfo_width(), window.winfo_height()
    script = f'''
Add-Type -AssemblyName System.Drawing
Add-Type -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool SetProcessDPIAware();' -Name Dpi -Namespace DisplayCapture
[void][DisplayCapture.Dpi]::SetProcessDPIAware()
$bitmap = [System.Drawing.Bitmap]::new({width}, {height})
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
try {{
    $graphics.CopyFromScreen({x}, {y}, 0, 0, $bitmap.Size)
    $bitmap.Save($env:SA_DISPLAY_PANEL_CAPTURE, [System.Drawing.Imaging.ImageFormat]::Png)
}} finally {{
    $graphics.Dispose()
    $bitmap.Dispose()
}}
'''
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                   env=dict(os.environ, SA_DISPLAY_PANEL_CAPTURE=str(path)), check=True, timeout=15)


def verify_preview(dll, build, output, screenshot):
    settings = output / 'live preview settings.bin'
    image = output / 'live-preview.png'
    store = SettingsStore(dll, settings)
    command = preview_command(dll, settings, build, output / 'local catalog')
    command.extend(['--seconds', '4', '--capture', str(image)])
    supports_limit = 'window_client_limit_base_sha256' in read_manifest(build / 'build_verification.json')
    window = tk.Tk()
    panel = DisplayPanel(window, store, command, preview_client_limit=supports_limit)
    panel.values['resolution'].set('1920 × 1080' if supports_limit else '640 × 480')
    if supports_limit:
        assert not panel.fit_preview.get()
        panel.fit_preview_control.invoke()
        assert panel.fit_preview.get()
    panel.values['aspect'].set('16:9')
    panel.changed()
    process = None
    stdout, stderr = output / 'preview-stdout.json', output / 'preview-stderr.txt'
    launch = subprocess.Popen
    try:
        with stdout.open('wb') as reports, stderr.open('wb') as notices:
            with patch('host_display_panel.subprocess.Popen',
                       side_effect=lambda args: launch(args, stdout=reports, stderr=notices)) as start:
                panel.preview_button.invoke()
                process = panel.preview_process
                assert process is not None and store.load().output_width == (1920 if supports_limit else 640)
                sent = start.call_args.args[0]
                if supports_limit:
                    index = sent.index('--window-max-size')
                    assert sent[index + 1:index + 3] == ['1280', '720']
                else:
                    assert '--window-max-size' not in sent
                assert panel.preview_button.instate(['disabled'])
                panel.preview_button.invoke()
                assert start.call_count == 1

        deadline = time.monotonic() + 12
        while 'Preview is watching' not in stderr.read_text(encoding='utf-8'):
            assert process.poll() is None and time.monotonic() < deadline, stderr.read_text(encoding='utf-8')
            window.update()
            time.sleep(0.025)
        panel.values['aspect'].set('4:3')
        if supports_limit:
            panel.values['resolution'].set('2560 × 1440')
        panel.values['render'].set('25%')
        panel.values['fps'].set('120')
        panel.values['texture'].set('Off')
        panel.changed()
        assert panel.summary.get() == ('Internal resolution 480 × 360' if supports_limit
                                       else 'Internal resolution 160 × 120')
        panel.save_button.invoke()
        assert store.load().texture_percent == 0
        if screenshot:
            capture(window, output / 'display-panel-live.png')
        assert process.wait(timeout=12) == 0, stderr.read_text(encoding='utf-8')
        deadline = time.monotonic() + 2
        while panel.preview_process is not None and time.monotonic() < deadline:
            window.update()
            time.sleep(0.025)
        assert panel.preview_process is None and panel.preview_button.instate(['!disabled'])
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        window.destroy()

    report = json.loads(stdout.read_bytes())
    assert report['settings_reloads'] == 1
    expected_output = [2560, 1440] if supports_limit else [640, 480]
    assert report['settings'] == dict(output=expected_output, fps=120, texture_percent=0, hd_enabled=False)
    if supports_limit:
        assert report['window_client_size'] == [1280, 720]
        assert report['content'] == [320, 0, 1920, 1440] and report['render_size'] == [480, 360]
    else:
        assert report['content'] == [0, 0, 640, 480] and report['render_size'] == [160, 120]
        assert 'window_client_size' not in report
    assert report['texture_bindings'] == report['sampler_bindings'] == 0
    return dict(preview=report, duplicate_launch_prevented=True, button_reenabled_on_close=True,
                preview_image_sha256=sha(image),
                panel_image_sha256=sha(output / 'display-panel-live.png') if screenshot else None)


def verify(dll, output, screenshot, preview_build=None):
    output.mkdir()
    if screenshot:
        C.WinDLL('user32').SetProcessDPIAware()
    settings = output / 'display settings.bin'
    store = SettingsStore(dll, settings)
    window = tk.Tk()
    panel = DisplayPanel(window, store)
    window.update()
    assert panel.summary.get() == 'Internal resolution 960 × 720'
    assert not settings.exists()

    def choose(key, value):
        control = panel.controls[key]
        control.current(control['values'].index(value))
        control.event_generate('<<ComboboxSelected>>')
        window.update()

    choose('resolution', '7680 × 4320')
    choose('aspect', '16:9')
    choose('fps', '120')
    choose('render', '25%')
    panel.hd_control.invoke()
    choose('texture', 'Off')
    assert panel.hd_control.instate(['disabled'])
    assert panel.summary.get() == 'Internal resolution 1920 × 1080'
    panel.save_button.invoke()
    assert panel.status.get() == 'Settings saved.'
    window.destroy()

    window = tk.Tk()
    panel = DisplayPanel(window, SettingsStore(dll, settings))
    window.update()
    saved = panel.selected()
    assert (saved.output_width, saved.output_height, saved.render_percent, saved.fps) == (7680, 4320, 25, 120)
    assert (saved.aspect_width, saved.aspect_height, saved.texture_percent, saved.hd_textures) == (16, 9, 0, 1)
    assert panel.hd_control.instate(['disabled'])
    choose('texture', '50%')
    assert panel.hd_control.instate(['!disabled']) and panel.hd.get()
    panel.save_button.invoke()
    assert panel.status.get() == 'Settings saved.' and store.load().texture_percent == 50
    preview = output / 'display-settings-panel.png'
    if screenshot:
        capture(window, preview)
        assert preview.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    panel.reset_button.invoke()
    assert panel.summary.get() == 'Internal resolution 960 × 720'
    window.destroy()
    assert store.load().output_width == 7680 and store.load().texture_percent == 50

    result = dict(saved_then_reopened=True, restore_without_save_preserved_file=True,
                  texture_off_disables_hd_control=True, reenable_restores_hd_preference=True,
                  preview_sha256=sha(preview) if screenshot else None,
                  settings_library_sha256=sha(dll), settings_file_sha256=sha(settings),
                  panel_sha256=sha(Path(__file__).with_name('host_display_panel.py')),
                  verifier_sha256=sha(Path(__file__)))
    if preview_build is not None:
        result['live_preview'] = verify_preview(dll, preview_build, output, screenshot)
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dll', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--screenshot', action='store_true')
    parser.add_argument('--preview-build', type=Path)
    args = parser.parse_args()
    verify(args.dll.resolve(), args.output.resolve(), args.screenshot,
           args.preview_build.resolve() if args.preview_build is not None else None)
