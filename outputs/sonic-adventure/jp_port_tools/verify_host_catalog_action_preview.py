"""Verify the authored catalog scene through the ordinary preview launcher."""

import argparse
import json
from pathlib import Path

from PIL import Image

from host_display_panel import Settings, SettingsStore
from host_display_preview import run_preview
from host_preview_input_map import BUTTONS
from host_windows_input import Sample, Source
from verify_host_preview_audio_mix import expected_mix
from verify_host_preview_voices import write_fixture
from verify_native_gpu import sha


def verify(build, scene_build, settings_dll, input_dll, audio_dll, output):
    output.mkdir()
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    track = output / 'captions.json'
    track.write_text(json.dumps(dict(version=1, language='en', cues=[
        dict(start_tick=0, end_tick=150, text='Native catalog action', voice='voice.wav'),
    ])), encoding='utf-8')
    expected = expected_mix(write_fixture(output / 'voice.wav', 4800, 2))
    mapping = output / 'input-map.json'
    mapping.write_text('{"version":1,"bindings":{"reset":"b"}}\n', encoding='utf-8')
    results = []
    for target in (60, 120, 240):
        assert store.save(Settings(320, 320, 100, target, 0, 0, 0, 0)) == 0
        polls = 0

        @Source
        def pad(_context, samples):
            nonlocal polls
            polls += 1
            buttons = BUTTONS['b'] if polls in (2, 3, 7) else 0
            axis = 127 if 8 <= polls <= 16 else 0
            samples[0] = Sample(1, buttons, axis, 0, 0, 0, 0, 0)
            return 1

        screenshot = output / f'catalog-action-{target}.png'
        report = run_preview(build, settings_dll, settings, output / 'catalog', seconds=1,
                             capture=screenshot, input_dll=input_dll, input_source=pad,
                             input_map=mapping, audio_dll=audio_dll, mute_audio=True,
                             subtitle_track=track, present_mode='buffered', interpolate_motion=True,
                             catalog_action_build=scene_build)
        assert report['catalog_action_scene'] and report['all_native_frames_released']
        assert report['input'] == dict(polls=polls, source_kind=1, reset_presses=2, position_units=1143)
        assert report['simulation_steps'] == polls == report['elapsed_ns'] * 60 // 1_000_000_000
        assert report['presentation_intervals'] == report['elapsed_ns'] * target // 1_000_000_000
        pacing = report['presentation_pacing']
        assert pacing['due_batches'] + pacing['coalesced_intervals'] == report['presentation_intervals']
        assert pacing['queue_not_ready'] == 0
        assert pacing['due_batches'] == report['presents'] + pacing['swapchain_busy'] + pacing['window_occluded']
        assert report['subtitles']['active_bounds'] == [0, 150]
        assert report['audio']['pcm_hash'] == expected['pcm_hash']
        assert report['audio']['consumed_frames'] == expected['frames']
        assert report['audio']['accepted_cues'] == 2 and report['audio']['mixed_overlap_frames'] == 1920
        assert report['audio']['dropped_mix_frames'] == 0
        assert report['texture_bindings'] == report['sampler_bindings'] == report['uploaded_texels'] == 0
        with Image.open(screenshot) as shot:
            assert shot.size == (320, 320)
            frame = shot.convert('RGBA')
            scene = frame.crop((0, 0, 320, 250))
            caption = frame.crop((10, 262, 310, 314))
            scene_colors = {color: count for count, color in scene.getcolors(320 * 250)}
            caption_colors = {color: count for count, color in caption.getcolors(300 * 52)}
        assert scene_colors.get((158, 87, 235, 255), 0) > 100, scene_colors
        assert caption_colors.get((255, 255, 255, 255), 0) > 30, caption_colors
        assert caption_colors.get((24, 33, 45, 255), 0) > 1000
        report.update(screenshot_sha256=sha(screenshot), authored_scene_pixels=scene_colors[(158, 87, 235, 255)],
                      caption_glyph_pixels=caption_colors[(255, 255, 255, 255)])
        results.append(report)
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                 physical_input_verified=False, speaker_output_verified=False,
                 targets=results, scene_build_manifest_sha256=sha(scene_build / 'build_verification.json'),
                 source_sha256={name: sha(Path(__file__).with_name(name)) for name in (
                     'host_catalog_action_preview.py', 'host_catalog_hierarchy.py', 'host_display_preview.py',
                     'verify_native_paced_presentation.py', Path(__file__).name)})
    (output / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    print('Catalog action, remapped input, caption pixels and mixed PCM passed at all three targets.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'scene-build', 'settings-dll', 'input-dll', 'audio-dll', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(*(path.resolve() for path in (args.build, args.scene_build, args.settings_dll,
                                       args.input_dll, args.audio_dll, args.output)))
