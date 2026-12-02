"""Verify that Windows plays a single PCM stream containing voices and input cues."""

import argparse
import json
from pathlib import Path
import struct

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_display_preview import run_preview
from host_preview_audio_mix import PreviewAudioMixer
from host_preview_input_map import PAD_A
from host_windows_audio import F
from host_windows_input import Sample, Source
from verify_host_preview_voices import write_fixture
from verify_native_audio import fnv


def expected_mix(voice):
    tone = []
    combined = bytearray(voice)
    for index in range(1920):
        amplitude = 20 - abs(index % 80 - 40)
        fade = min(index, 1919 - index, 240)
        value = F(amplitude * fade / 48000).value
        tone.append(struct.pack('<ff', value, value))
        offset = (1600 + index) * 8
        left, right = struct.unpack_from('<ff', voice, offset)
        struct.pack_into('<ff', combined, offset, left + value, right + value)
    # The second reset starts after the voice, then pads its last block.
    combined.extend(b''.join(tone))
    combined.extend(bytes(480 * 8))
    return dict(frames=len(combined) // 8, pcm_hash=f'{fnv(combined):016x}')


def verify_lane_switch():
    class Stream:
        def __init__(self):
            self.blocks = []

        def submit(self, samples):
            self.blocks.append(tuple(samples))
            return True

        def discard_queued(self):
            self.blocks.clear()

    stream = Stream()
    mixer = PreviewAudioMixer(stream)
    mixer.voice.submit((F * 3200)(*([0.25] * 3200)))
    mixer.effects.submit((F * 3200)(*([0.125] * 3200)))
    mixer.render()
    assert stream.blocks == [(0.375,) * 1600]
    mixer.voice.discard_queued()
    mixer.voice.submit((F * 1600)(*([-0.25] * 1600)))
    mixer.render()
    assert stream.blocks == [(-0.125,) * 1600] and not mixer.effects.clips and not mixer.voice.clips


def verify(build, settings_dll, input_dll, audio_dll, output):
    verify_lane_switch()
    output.mkdir()
    expected = expected_mix(write_fixture(output / 'voice.wav', 4800, 2))
    settings = output / 'display.bin'
    track = output / 'track.json'
    track.write_text(json.dumps(dict(version=1, language='en', cues=[
        dict(start_tick=0, end_tick=120, text='Voice and reset cue', voice='voice.wav'),
    ])), encoding='utf-8')
    store = SettingsStore(settings_dll, settings)
    results = []
    for fps in (60, 120, 240):
        assert store.save(Settings(320, 320, 100, fps, 0, 0, 0, 0)) == 0
        polls = 0

        @Source
        def scripted_pad(_context, samples):
            nonlocal polls
            polls += 1
            samples[0] = Sample(1, PAD_A if polls in (2, 3, 7) else 0, 0, 0, 0, 0, 0, 0)
            return 1

        capture = output / f'mix-{fps}.png'
        report = run_preview(build, settings_dll, settings, output / 'catalog', motion=True, seconds=1,
                             input_dll=input_dll, input_source=scripted_pad, audio_dll=audio_dll,
                             mute_audio=True, subtitle_track=track, capture=capture,
                             interpolate_motion=True, present_mode='buffered')
        assert report['input']['polls'] == polls == report['simulation_steps']
        assert report['input']['reset_presses'] == 2 and report['all_native_frames_released']
        assert report['subtitles']['active_bounds'] == [0, 120]
        actual = report['audio'].copy()
        assert actual.pop('startup_render_ns') > 0
        assert actual == dict(
            accepted_cues=2, dropped_cues=0, voice_cues=[
                dict(cue_tick=0, submitted_tick=0, skipped_frames=0, frames=4800)],
            dropped_voice_cues=0, mixed_overlap_frames=1920, dropped_mix_frames=0,
            submitted_frames=expected['frames'], consumed_frames=expected['frames'],
            queued_frames=0, pcm_hash=expected['pcm_hash'], sample_rate=48000, muted=True,
            worker_closed=True), report['audio']
        results.append(dict(report, screenshot_sha256=sha(capture)))
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                 speaker_output_verified=False, same_pcm_at_all_targets=True,
                 voice_replacement_keeps_remaining_effect=True, results=results,
                 source_sha256={name: sha(Path(__file__).with_name(name)) for name in
                                ('host_preview_audio_mix.py', 'host_display_preview.py', Path(__file__).name)},
                 audio_dll_sha256=sha(audio_dll), input_dll_sha256=sha(input_dll),
                 settings_dll_sha256=sha(settings_dll))
    (output / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    print(f'WASAPI mix matched at all three targets: {expected["frames"]} frames, {expected["pcm_hash"]}.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'settings-dll', 'input-dll', 'audio-dll', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(*(path.resolve() for path in (args.build, args.settings_dll, args.input_dll, args.audio_dll, args.output)))
