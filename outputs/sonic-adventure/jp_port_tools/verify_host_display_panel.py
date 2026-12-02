"""Exercise the Windows panel's real control callbacks and save/reopen workflow."""

import argparse
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import tkinter as tk

from build_native_aspect_window import sha
from host_display_panel import DisplayPanel, SettingsStore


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


def verify(dll, output, screenshot):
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
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dll', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--screenshot', action='store_true')
    args = parser.parse_args()
    verify(args.dll.resolve(), args.output.resolve(), args.screenshot)
