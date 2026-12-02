"""Verify input polling and press edges through the Windows preview display loop."""

import argparse
import json
from pathlib import Path
import struct
from types import SimpleNamespace

from PIL import Image, ImageChops

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_display_preview import PreviewControls, run_preview
from host_preview_input_map import BUTTONS, InputMap, PAD_A, PAD_LEFT, PAD_RIGHT, PAD_START
from host_windows_input import Sample, Source
from verify_native_audio import fnv


def expected_cue_hash():
    pcm = bytearray()
    for index in range(1920):
        amplitude = 20 - abs(index % 80 - 40)
        fade = min(index, 1919 - index, 240)
        magnitude = abs(amplitude) * fade / 48000
        value = -magnitude if amplitude < 0 else magnitude
        pcm.extend(struct.pack('<ff', value, value))
    return f'{fnv(pcm):016x}'


def verify_map(path):
    rejected = []
    for invalid in ({'version': True}, {'version': 1, 'dead_zone': True},
                    {'version': 1, 'invert_axis': 1}, {'version': 1, 'bindings': {'left': 'space'}},
                    {'version': 1, 'bindings': {'reset': 'start'}}, {'version': 1, 'binding': {}},
                    {'version': 1, 'dead_zone': 128}, {'version': 1, 'bindings': {'jump': 'b'}}):
        path.write_text(json.dumps(invalid), encoding='utf-8')
        try:
            InputMap.read(path)
        except ValueError:
            rejected.append(invalid)
        else:
            raise AssertionError(f'Accepted an invalid preview input map {invalid}')
    path.write_text(' ' * 4097, encoding='utf-8')
    try:
        InputMap.read(path)
    except ValueError:
        rejected.append('oversized')
    else:
        raise AssertionError('Accepted an oversized preview input map')
    path.write_text('{"version": 1}', encoding='utf-8')
    assert InputMap.read(path) == InputMap()
    path.write_text(json.dumps(dict(version=1, dead_zone=64, invert_axis=True,
                                    bindings=dict(reset='b', vmu='dpad_up', left='x', right='y'))),
                    encoding='utf-8')
    mapping = InputMap.read(path)
    active = iter((PAD_START, mapping.vmu, 0, mapping.vmu))
    device = SimpleNamespace(next_pad=lambda: SimpleNamespace(press=next(active), on=0, x1=0))
    invocations = []
    controls = PreviewControls(device, start_vmu=lambda: invocations.append('start'), mapping=mapping)
    controls.advance(4)
    assert invocations == ['start', 'start']
    return len(rejected)


def verify(build, settings_dll, input_dll, output, *, audio_dll=None, interpolate=False, remapped=False):
    output.mkdir()
    settings = output / 'display-settings.bin'
    catalog = output / 'local-catalog'
    store = SettingsStore(settings_dll, settings)
    mapping = output / 'input-map.json' if remapped else None
    if remapped:
        rejected_maps = verify_map(mapping)
        remap_samples = (
            (4, PAD_A, 0), (8, BUTTONS['y'], 0), (12, BUTTONS['b'], 0), (16, 0, 64),
            (20, 0, 100), (24, BUTTONS['x'], -100), (28, BUTTONS['x'] | BUTTONS['y'], 127),
            (30, 0, 0),
        )
    results = []
    for fps in (60, 120, 240):
        assert store.save(Settings(320, 320, 100, fps, 0, 0, 0, 0)) == 0
        polls = 0

        @Source
        def scripted_pad(_context, samples):
            nonlocal polls
            polls += 1
            if remapped:
                buttons, axis = next(((button, axis) for end, button, axis in remap_samples if polls <= end),
                                     (0, 0))
            elif polls <= 8:
                buttons, axis = 0, 127
            elif polls <= 22:
                buttons, axis = PAD_A, 127
            elif polls <= 24:
                buttons, axis = PAD_LEFT | PAD_RIGHT, 127
            elif polls <= 26:
                buttons, axis = 0, 10
            else:
                buttons, axis = PAD_LEFT, 127
            samples[0] = Sample(int(polls <= 30), buttons, axis, 0, 0, 0, 0, 0)
            return 1

        screenshot = output / f'input-{fps}.png'
        report = run_preview(build, settings_dll, settings, catalog, motion=True, seconds=1,
                             capture=screenshot, input_dll=input_dll, input_source=scripted_pad,
                             audio_dll=audio_dll, mute_audio=audio_dll is not None,
                             input_map=mapping,
                             interpolate_motion=interpolate, present_mode='buffered' if interpolate else 'waitable')
        assert polls == report['simulation_steps'] == report['input']['polls']
        position = -4 * (100 + 127) if remapped else (13 - 4) * 127
        assert report['input'] == dict(polls=polls, source_kind=1, reset_presses=1,
                                       position_units=position)
        assert report['all_native_frames_released'] and report['presents'] > 0
        assert report['capture_simulation_step'] == polls
        if interpolate:
            assert polls - 1 <= report['capture_pose_step'] < polls
        if audio_dll is not None:
            assert report['audio'] == dict(accepted_cues=1, dropped_cues=0, submitted_frames=1920,
                                          consumed_frames=1920, queued_frames=0,
                                          pcm_hash=expected_cue_hash(), sample_rate=48000,
                                          muted=True, worker_closed=True), report['audio']
        with Image.open(screenshot) as image:
            rgb = image.convert('RGB')
            bounds = ImageChops.difference(rgb, Image.new('RGB', rgb.size, rgb.getpixel((0, 0)))).getbbox()
        shift = report['input']['position_units'] * 5 / 512
        expected_bounds = (50 + shift, 50, 270 + shift, 245)
        assert bounds is not None and all(abs(got - expected) <= 2
                                          for got, expected in zip(bounds, expected_bounds)), bounds
        report.update(triangle_bounds=bounds, screenshot_sha256=sha(screenshot))
        results.append(report)

    assert len({report['screenshot_sha256'] for report in results}) == 1
    assert store.save(Settings(320, 320, 100, 60, 0, 0, 0, 0)) == 0
    stock = run_preview(build, settings_dll, settings, catalog, 3, motion=True, input_dll=input_dll)
    assert stock['input']['source_kind'] == 2 and stock['input']['polls'] == stock['simulation_steps'] > 0
    assert stock['all_native_frames_released']
    result = dict(scripted_samples=results, stock_provider=stock['input'],
                  physical_input_verified=False, playable=False, retail_assets_used=False,
                  overall_completion_percent=10, input_dll_sha256=sha(input_dll),
                  settings_dll_sha256=sha(settings_dll),
                  renderer_manifest_sha256=sha(build / 'build_verification.json'))
    if remapped:
        result.update(action_mapping_verified=True, invalid_maps_rejected=rejected_maps,
                      remapped_vmu_dispatch_verified=True, input_map_sha256=sha(mapping),
                      mapping_source_sha256=sha(Path(__file__).with_name('host_preview_input_map.py')),
                      launcher_sha256=sha(Path(__file__).with_name('host_display_preview.py')),
                      verifier_sha256=sha(Path(__file__)))
    if audio_dll is not None:
        result.update(audio_dll_sha256=sha(audio_dll), speaker_output_verified=False,
                      actual_WASAPI_pcm_consumed=True)
    evidence = json.dumps(result, indent=2) + '\n'
    (output / 'verification.json').write_text(evidence, encoding='utf-8')
    print(evidence, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'settings-dll', 'input-dll', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--audio-dll', type=Path, help='also verify the muted reset cue in real WASAPI')
    parser.add_argument('--interpolate-motion', action='store_true', help='verify input while rendering sub-tick poses')
    parser.add_argument('--remapped', action='store_true', help='exercise different buttons and analog settings')
    args = parser.parse_args()
    verify(args.build.resolve(), args.settings_dll.resolve(), args.input_dll.resolve(), args.output.resolve(),
           audio_dll=args.audio_dll.resolve() if args.audio_dll is not None else None,
           interpolate=args.interpolate_motion, remapped=args.remapped)
