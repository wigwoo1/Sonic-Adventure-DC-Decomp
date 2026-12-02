"""Edit the native renderer's Windows display settings without retail assets."""

import argparse
import ctypes as C
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from host_preview_build import read_manifest
from host_subtitles import (
    read_language_preference, read_subtitle_library, resolve_language, save_language_preference,
)


class Settings(C.Structure):
    _fields_ = [(name, C.c_uint32) for name in (
        'output_width', 'output_height', 'render_percent', 'fps',
        'aspect_width', 'aspect_height', 'texture_percent', 'hd_textures')]


class SettingsStore:
    def __init__(self, dll, path):
        self.path = str(path)
        self.library = C.CDLL(str(dll))
        self.library.host_display_settings_defaults.argtypes = [C.POINTER(Settings)]
        self.library.host_display_settings_defaults.restype = None
        for name in ('read', 'write'):
            function = getattr(self.library, 'host_display_settings_' + name)
            function.argtypes = [C.c_wchar_p, C.POINTER(Settings)]
            function.restype = C.c_int

    def defaults(self):
        values = Settings()
        self.library.host_display_settings_defaults(C.byref(values))
        return values

    def load(self):
        values = self.defaults()
        result = self.library.host_display_settings_read(self.path, C.byref(values))
        if result not in (0, 2):
            raise ValueError('The settings file could not be loaded. The existing file is preserved.')
        return values

    def save(self, values):
        return self.library.host_display_settings_write(self.path, C.byref(values))


class DisplayPanel:
    RESOLUTIONS = ('640 × 480', '960 × 720', '1280 × 720', '1920 × 1080',
                   '2560 × 1440', '3840 × 2160', '7680 × 4320')
    ASPECTS = ('Fill window', '4:3', '16:9', '21:9')
    FRAME_RATES = ('60', '120', '240')
    TEXTURES = ('Off', '25%', '50%', '75%', '100%')
    LANGUAGE_LABELS = {'en': 'English (en)', 'ja': 'Japanese (ja)'}

    def __init__(self, window, store, preview=None, subtitle_library=None, *, preview_client_limit=False):
        self.store = store
        self.window = window
        self.preview = preview
        self.preview_process = None
        settings = store.load()
        window.title('Display settings')
        window.resizable(True, False)
        window.minsize(500, 410)
        self.values = {name: tk.StringVar(window) for name in (
            'resolution', 'aspect', 'fps', 'render', 'texture')}
        self.hd = tk.BooleanVar(window)
        self.summary = tk.StringVar(window)
        self.status = tk.StringVar(window)
        self.controls = {}
        self.languages = {}
        self.fit_preview = tk.BooleanVar(window)

        style = ttk.Style(window)
        style.configure('PanelTitle.TLabel', font=('Segoe UI', 19, 'bold'))
        style.configure('PanelSection.TLabel', font=('Segoe UI', 10, 'bold'))
        style.configure('PanelDetail.TLabel', foreground='#465870')
        main = ttk.Frame(window, padding=(24, 20))
        main.pack(fill='both', expand=True)
        main.columnconfigure(1, weight=1)
        ttk.Label(main, text='Display settings', style='PanelTitle.TLabel').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 12))

        ttk.Label(main, text='Display', style='PanelSection.TLabel').grid(row=1, column=0, sticky='w')
        self.add_option(main, 2, 'Output resolution', 'resolution', self.RESOLUTIONS)
        self.add_option(main, 3, 'Aspect ratio', 'aspect', self.ASPECTS)
        self.add_option(main, 4, 'Frame rate limit', 'fps', self.FRAME_RATES)
        self.add_option(main, 5, 'Render resolution', 'render', ('25%', '50%', '75%', '100%'))
        ttk.Label(main, textvariable=self.summary, style='PanelDetail.TLabel').grid(
            row=6, column=1, sticky='w', pady=(0, 10))

        ttk.Separator(main).grid(row=7, column=0, columnspan=2, sticky='ew', pady=(1, 12))
        ttk.Label(main, text='Textures', style='PanelSection.TLabel').grid(row=8, column=0, sticky='w')
        self.add_option(main, 9, 'Texture resolution', 'texture', self.TEXTURES)
        self.hd_control = ttk.Checkbutton(main, text='Use HD textures', variable=self.hd,
                                          command=self.changed)
        self.hd_control.grid(row=10, column=1, sticky='w', pady=(0, 5))
        ttk.Label(main, text='Off uses vertex colors. HD and texture scaling are saved preferences.',
                  style='PanelDetail.TLabel', wraplength=414).grid(
            row=11, column=0, columnspan=2, sticky='w', pady=(0, 12))

        action_row = 12
        if subtitle_library is not None:
            default, tracks = read_subtitle_library(subtitle_library)
            selected = resolve_language(default, tracks, read_language_preference(Path(store.path)))
            self.languages = {self.LANGUAGE_LABELS.get(code, code): code for code in tracks}
            self.values['language'] = tk.StringVar(window, value=self.LANGUAGE_LABELS.get(selected, selected))
            self.add_option(main, action_row, 'Preview language', 'language', tuple(self.languages))
            self.controls['language'].bind('<<ComboboxSelected>>', self.save_preview_language)
            action_row += 1
        if preview is not None and preview_client_limit:
            self.fit_preview_control = ttk.Checkbutton(
                main, text='Fit preview window within 1280 × 720', variable=self.fit_preview)
            self.fit_preview_control.grid(row=action_row, column=0, columnspan=2, sticky='w', pady=(0, 10))
            action_row += 1
        actions = ttk.Frame(main)
        actions.grid(row=action_row, column=0, columnspan=2, sticky='ew')
        self.reset_button = ttk.Button(actions, text='Restore defaults', command=self.reset)
        self.reset_button.pack(side='left')
        if preview is not None:
            self.preview_button = ttk.Button(actions, text='Open preview', command=self.open_preview)
            self.preview_button.pack(side='left', padx=(8, 0))
        self.save_button = ttk.Button(actions, text='Save', command=self.save)
        self.save_button.pack(side='right')
        ttk.Button(actions, text='Close', command=window.destroy).pack(side='right', padx=(0, 8))
        ttk.Label(main, textvariable=self.status).grid(row=action_row + 1, column=0, columnspan=2,
                                                     sticky='w', pady=(8, 0))
        self.set_values(settings)
        window.bind('<Control-s>', lambda _event: self.save())
        window.bind('<Escape>', lambda _event: window.destroy())
        self.controls['resolution'].focus_set()

    def add_option(self, frame, row, label, key, choices):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=(0, 20), pady=4)
        control = ttk.Combobox(frame, values=choices, textvariable=self.values[key], state='readonly')
        control.grid(row=row, column=1, sticky='ew', pady=4)
        control.bind('<<ComboboxSelected>>', self.changed)
        self.controls[key] = control

    def set_values(self, settings):
        choices = {
            'resolution': f'{settings.output_width} × {settings.output_height}',
            'aspect': f'{settings.aspect_width}:{settings.aspect_height}' if settings.aspect_width else 'Fill window',
            'render': f'{settings.render_percent}%', 'fps': str(settings.fps),
            'texture': f'{settings.texture_percent}%' if settings.texture_percent else 'Off',
        }
        for key, value in choices.items():
            items = tuple(self.controls[key]['values'])
            if value not in items:
                self.controls[key]['values'] = (*items, value)
            self.values[key].set(value)
        self.hd.set(bool(settings.hd_textures))
        self.changed()

    def selected(self):
        width, height = map(int, self.values['resolution'].get().split(' × '))
        aspect = self.values['aspect'].get()
        aw, ah = (0, 0) if aspect == 'Fill window' else map(int, aspect.split(':'))
        texture = self.values['texture'].get()
        return Settings(width, height, int(self.values['render'].get()[:-1]), int(self.values['fps'].get()),
                        aw, ah, 0 if texture == 'Off' else int(texture[:-1]), int(self.hd.get()))

    def changed(self, _event=None):
        settings = self.selected()
        self.hd_control.state(['!disabled' if settings.texture_percent else 'disabled'])
        width, height = settings.output_width, settings.output_height
        aw, ah = settings.aspect_width, settings.aspect_height
        if height * aw > width * ah:
            height = width * ah // aw
        elif height * aw < width * ah:
            width = height * aw // ah
        if width and height:
            self.summary.set(f'Internal resolution {max(1, width * settings.render_percent // 100)} × '
                             f'{max(1, height * settings.render_percent // 100)}')
        else:
            self.summary.set('The selected aspect does not fit this output size.')
        self.status.set('')

    def reset(self):
        self.set_values(self.store.defaults())
        self.status.set('Defaults selected. Choose Save to keep them.')

    def save(self):
        result = self.store.save(self.selected())
        if result == 0:
            self.status.set('Settings saved.')
            return True
        elif result == 1:
            self.status.set('These settings cannot be saved. Check the selected resolution and aspect ratio.')
        else:
            self.status.set('Could not save settings. The previous file is preserved.')
        return False

    def save_preview_language(self, _event=None):
        try:
            save_language_preference(Path(self.store.path), self.languages[self.values['language'].get()])
        except OSError:
            self.status.set('Could not save the preview language. This window can still use it.')
        else:
            self.status.set('Preview language saved.')

    def open_preview(self):
        if self.preview_process is not None or not self.save():
            return
        try:
            command = list(self.preview)
            if self.fit_preview.get():
                command.extend(['--window-max-size', '1280', '720'])
            if self.languages:
                command += ['--subtitle-language', self.languages[self.values['language'].get()]]
            self.preview_process = subprocess.Popen(command)
        except OSError:
            self.status.set('Could not start the display preview.')
            return
        self.preview_button.state(['disabled'])
        self.status.set('Preview opened. Save to apply changes.')
        self.window.after(250, self.check_preview)

    def check_preview(self):
        code = self.preview_process.poll()
        if code is None:
            self.window.after(250, self.check_preview)
            return
        self.preview_process = None
        self.preview_button.state(['!disabled'])
        self.status.set('Preview closed.' if code == 0 else 'Preview exited with an error. See the console.')


def preview_command(dll, settings, build, catalog, *, subtitle_library=None, subtitle_font=None,
                    audio_dll=None, voice_ffmpeg=None):
    script = Path(__file__).with_name('host_display_preview.py').resolve()
    command = [sys.executable, '-B', str(script), '--build', str(build.resolve()),
               '--settings-dll', str(dll.resolve()), '--settings', str(settings.resolve()),
               '--catalog', str(catalog.resolve()), '--watch']
    if subtitle_library is not None:
        command.extend(['--motion', '--subtitle-library', str(subtitle_library.resolve()), '--watch-language'])
        for flag, path in (('--subtitle-font', subtitle_font), ('--audio-dll', audio_dll),
                           ('--voice-ffmpeg', voice_ffmpeg)):
            if path is not None:
                command.extend([flag, str(path.resolve())])
    return command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dll', required=True, type=Path, help='Native display settings library')
    parser.add_argument('--settings', required=True, type=Path, help='Settings file to edit')
    parser.add_argument('--preview-build', type=Path, help='Enable the renderer preview button')
    parser.add_argument('--catalog', type=Path, help='Local HD catalog for the preview')
    parser.add_argument('--subtitle-library', type=Path, help='Enable language selection for the preview')
    parser.add_argument('--subtitle-font', type=Path, help='Font file for the selected caption track')
    parser.add_argument('--preview-audio-dll', type=Path, help='Enable preview voice playback')
    parser.add_argument('--voice-ffmpeg', type=Path, help='FFmpeg executable for preview ADX voices')
    args = parser.parse_args()
    if (args.preview_build is None) != (args.catalog is None):
        parser.error('--preview-build and --catalog must be supplied together')
    if args.subtitle_library is not None and args.preview_build is None:
        parser.error('--subtitle-library requires --preview-build and --catalog')
    if args.subtitle_library is None and any((args.subtitle_font, args.preview_audio_dll, args.voice_ffmpeg)):
        parser.error('Caption fonts and voice playback require --subtitle-library')
    if args.voice_ffmpeg is not None and args.preview_audio_dll is None:
        parser.error('--voice-ffmpeg requires --preview-audio-dll')
    command = (preview_command(args.dll, args.settings, args.preview_build, args.catalog,
                               subtitle_library=args.subtitle_library, subtitle_font=args.subtitle_font,
                               audio_dll=args.preview_audio_dll, voice_ffmpeg=args.voice_ffmpeg)
               if args.preview_build is not None else None)
    window = tk.Tk()
    try:
        can_limit_client = args.preview_build is not None and 'window_client_limit_base_sha256' in read_manifest(
            args.preview_build / 'build_verification.json')
        DisplayPanel(window, SettingsStore(args.dll.resolve(), args.settings.resolve()), command,
                     args.subtitle_library, preview_client_limit=can_limit_client)
    except (OSError, ValueError) as error:
        window.withdraw()
        messagebox.showerror('Display settings', str(error), parent=window)
        window.destroy()
        return 1
    window.mainloop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
