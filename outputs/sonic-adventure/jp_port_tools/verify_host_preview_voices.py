"""Verify authored WAV voices on the real Windows preview's subtitle timeline."""

import argparse
import ctypes as C
import json
from pathlib import Path
import struct
import subprocess
import sys
import wave

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_subtitles import SubtitleTrack
from host_voice_cues import VoiceTimeline, load_voices
from verify_native_audio import fnv


def write_fixture(path, frames, channels, rate=48000):
    source = bytearray()
    stereo = bytearray()
    for index in range(frames):
        left, right = (index % 64 - 32) * 400, (index % 31 - 15) * -710
        source.extend(struct.pack('<h', left) if channels == 1 else struct.pack('<hh', left, right))
        stereo.extend(struct.pack('<ff', left / 32768, (left if channels == 1 else right) / 32768))
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((channels, 2, rate, frames, 'NONE', 'not compressed'))
        wav.writeframes(source)
    return bytes(stereo)


def verify(build, settings_dll, audio_dll, output):
    output.mkdir()
    voices_dir = output / 'local voices'
    voices_dir.mkdir()
    first, second = voices_dir / 'mono.wav', voices_dir / 'stereo.wav'
    expected = {0: write_fixture(first, 4800, 1), 30: write_fixture(second, 8000, 2)}
    track_path = output / 'track.json'
    rows = [
        dict(start_tick=0, end_tick=15, text='First audio cue', voice='local voices/mono.wav'),
        dict(start_tick=30, end_tick=90, text='Second audio cue', voice='local voices/stereo.wav'),
    ]
    track_path.write_text(json.dumps(dict(version=1, language='en', cues=rows)), encoding='utf-8')
    hashes = {path: sha(path) for path in (track_path, first, second)}
    track = SubtitleTrack(track_path)
    clips = load_voices(track)
    assert bytes(clips[first]) == expected[0] and bytes(clips[second]) == expected[30]

    class SubmissionProbe:
        def __init__(self):
            self.payloads = []

        def submit(self, samples, *, start_frame):
            self.payloads.append(C.string_at(C.byref(samples, start_frame * 8), C.sizeof(samples) - start_frame * 8))
            return True

    probe = SubmissionProbe()
    timeline = VoiceTimeline(track, clips, probe)
    for tick in (2, 2, 4, 24, 32, 35, 90):
        timeline.advance(tick)
    assert probe.payloads == [expected[0][1600 * 8:], expected[30][1600 * 8:]]
    expired = SubmissionProbe()
    skipped = VoiceTimeline(track, clips, expired)
    skipped.advance(8)
    skipped.advance(90)
    assert not expired.payloads

    invalid = output / 'invalid.json'
    invalid.write_text(json.dumps(dict(version=1, language='en', cues=[dict(rows[0], voice='../external.wav')])),
                       encoding='utf-8')
    try:
        SubtitleTrack(invalid)
    except ValueError as error:
        assert 'inside the track folder' in str(error)
    else:
        raise AssertionError('Voice path escaped the track directory')
    wrong_rate = voices_dir / 'wrong-rate.wav'
    write_fixture(wrong_rate, 100, 1, rate=44100)
    invalid.write_text(json.dumps(dict(version=1, language='en', cues=[dict(rows[0], voice='local voices/wrong-rate.wav')])),
                       encoding='utf-8')
    try:
        load_voices(SubtitleTrack(invalid))
    except ValueError as error:
        assert '48 kHz' in str(error)
    else:
        raise AssertionError('The preview accepted an incompatible voice sample rate')

    script = Path(__file__).with_name('host_display_preview.py')
    settings = output / 'display-settings.bin'
    store = SettingsStore(settings_dll, settings)
    command = [sys.executable, '-B', str(script), '--build', str(build), '--settings-dll', str(settings_dll),
               '--settings', str(settings), '--catalog', str(output / 'catalog'), '--motion',
               '--subtitle-track', str(track_path), '--audio-dll', str(audio_dll), '--mute-audio', '--seconds', '1']
    samples = []
    for fps in (60, 120, 240):
        assert store.save(Settings(320, 320, 100, fps, 0, 0, 0, 0)) == 0
        screenshot = output / f'voice-{fps}.png'
        run = subprocess.run([*command, '--capture', str(screenshot)], capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stderr
        report = json.loads(run.stdout)
        assert report['subtitles']['active_bounds'] == [30, 90]
        audio = report['audio']
        assert audio['muted'] and audio['worker_closed'] and audio['sample_rate'] == 48000
        assert audio['queued_frames'] == audio['dropped_voice_cues'] == 0
        assert [row['cue_tick'] for row in audio['voice_cues']] == [0, 30]
        received = bytearray()
        for event in audio['voice_cues']:
            assert (event['submitted_tick'] - event['cue_tick']) * 800 == event['skipped_frames']
            payload = expected[event['cue_tick']][event['skipped_frames'] * 8:]
            assert len(payload) == event['frames'] * 8
            received.extend(payload)
        assert audio['submitted_frames'] == audio['consumed_frames'] == len(received) // 8
        assert audio['pcm_hash'] == f'{fnv(received):016x}'
        report['screenshot_sha256'] = sha(screenshot)
        samples.append(report)
    assert all(sha(path) == digest for path, digest in hashes.items())
    evidence = dict(samples=samples, actual_muted_WASAPI_pcm_verified=True, speaker_output_verified=False,
                    late_start_trim_verified=True, expired_cue_skipped=True, duplicate_ticks_ignored=True,
                    unsupported_rate_rejected=True, external_voice_path_rejected=True,
                    launcher_sha256=sha(script), verifier_sha256=sha(Path(__file__)), audio_dll_sha256=sha(audio_dll),
                    renderer_manifest_sha256=sha(build / 'build_verification.json'), retail_assets_used=False,
                    english_game_dialogue_verified=False, playable=False, overall_completion_percent=10)
    report = json.dumps(evidence, indent=2) + '\n'
    (output / 'verification.json').write_text(report, encoding='utf-8')
    print(report, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'settings-dll', 'audio-dll', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    args = parser.parse_args()
    verify(args.build.resolve(), args.settings_dll.resolve(), args.audio_dll.resolve(), args.output.resolve())
