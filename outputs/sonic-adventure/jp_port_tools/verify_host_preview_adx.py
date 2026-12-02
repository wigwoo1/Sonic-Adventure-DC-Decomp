"""Verify synthetic ADX and WAV cues through the Windows preview and WASAPI."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_subtitles import SubtitleTrack
from host_voice_cues import load_adx, load_voices, MAX_CLIP_FRAMES
from verify_host_preview_voices import write_fixture
from verify_native_audio import fnv


def encode(ffmpeg, path, source_filter):
    subprocess.run([str(ffmpeg), '-nostdin', '-loglevel', 'error', '-f', 'lavfi',
                    '-i', source_filter, '-c:a', 'adpcm_adx', '-f', 'adx', str(path)],
                   check=True, capture_output=True, timeout=10)


def require_error(action, message):
    try:
        action()
    except ValueError as error:
        assert message in str(error), str(error)
    else:
        raise AssertionError(f'Expected validation error containing {message!r}')


def verify(build, settings_dll, audio_dll, ffmpeg, output):
    output.mkdir()
    voices = output / 'local voices'
    voices.mkdir()
    mono, stereo, wav = (voices / name for name in ('mono.ADX', 'stereo.adx', 'local.wav'))
    encode(ffmpeg, mono, 'sine=frequency=330:sample_rate=22050:duration=0.1')
    encode(ffmpeg, stereo, 'aevalsrc=0.15*sin(2*PI*440*t)|0.06*cos(2*PI*660*t):s=44100:d=0.15')
    wav_pcm = write_fixture(wav, 2400, 1)
    track_path = output / 'track.json'
    paths = {0: mono, 15: stereo, 30: wav}
    track_path.write_text(json.dumps(dict(version=1, language='en', cues=[
        dict(start_tick=tick, end_tick=90 if tick == 30 else tick + 12, text=f'Local audio {tick}',
             voice=path.relative_to(output).as_posix())
        for tick, path in paths.items()])), encoding='utf-8')
    hashes = {path: sha(path) for path in (*paths.values(), track_path)}
    track = SubtitleTrack(track_path)
    require_error(lambda: load_voices(track), '--voice-ffmpeg')
    clips = load_voices(track, ffmpeg)
    assert bytes(clips[wav]) == wav_pcm
    mono_pcm, stereo_pcm = clips[mono], clips[stereo]
    assert abs(len(mono_pcm) // 2 - 4800) < 80
    assert abs(len(stereo_pcm) // 2 - 7200) < 40
    assert max(mono_pcm) > 0.05 and mono_pcm[::2] == mono_pcm[1::2]
    assert max(stereo_pcm[::2]) > 0.10 and 0.025 < max(stereo_pcm[1::2]) < 0.09

    invalid = voices / 'invalid.adx'
    invalid.write_bytes(b'Invalid local ADX fixture')
    require_error(lambda: load_adx(invalid, ffmpeg, MAX_CLIP_FRAMES), 'Could not decode')
    require_error(lambda: load_adx(mono, ffmpeg, 1), '40 seconds')
    long = voices / 'long.adx'
    encode(ffmpeg, long, 'sine=frequency=220:sample_rate=22050:duration=5.2')
    require_error(lambda: load_adx(long, ffmpeg, MAX_CLIP_FRAMES), 'five seconds')

    script = Path(__file__).with_name('host_display_preview.py')
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    command = [sys.executable, '-B', str(script), '--build', str(build), '--settings-dll', str(settings_dll),
               '--settings', str(settings), '--catalog', str(output / 'catalog'), '--motion',
               '--subtitle-track', str(track_path), '--audio-dll', str(audio_dll), '--voice-ffmpeg', str(ffmpeg),
               '--mute-audio', '--seconds', '1']
    runs = []
    for fps in (60, 120, 240):
        assert store.save(Settings(320, 320, 100, fps, 0, 0, 0, 0)) == 0
        capture = output / f'adx-{fps}.png'
        result = subprocess.run([*command, '--capture', str(capture)], capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        audio = report['audio']
        assert audio['muted'] and audio['worker_closed'] and audio['sample_rate'] == 48000
        assert report['simulation_steps'] == 60 and report['texture_bindings'] == report['sampler_bindings'] == 0
        assert report['subtitles']['active_bounds'] == [30, 90]
        assert audio['queued_frames'] == audio['dropped_voice_cues'] == 0
        assert [event['cue_tick'] for event in audio['voice_cues']] == list(paths)
        payload = bytearray()
        for event in audio['voice_cues']:
            tick = event['cue_tick']
            assert event['skipped_frames'] == (event['submitted_tick'] - tick) * 800
            data = bytes(clips[paths[tick]])[event['skipped_frames'] * 8:]
            assert len(data) == event['frames'] * 8
            payload.extend(data)
        assert audio['submitted_frames'] == audio['consumed_frames'] == len(payload) // 8
        assert audio['pcm_hash'] == f'{fnv(payload):016x}'
        runs.append(dict(fps_target=fps, audio=audio, screenshot_sha256=sha(capture)))
    assert all(sha(path) == value for path, value in hashes.items())
    sources = [script, Path(__file__), script.with_name('host_voice_cues.py'), script.with_name('host_subtitles.py')]
    evidence = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                    speaker_output_verified=False, actual_muted_WASAPI_pcm_verified=True,
                    mono_source_rate=22050, stereo_source_rate=44100, voice_inputs_unchanged=True,
                    invalid_and_overlength_inputs_rejected=True, ffmpeg_sha256=sha(ffmpeg),
                    source_sha256={path.name: sha(path) for path in sources}, runs=runs)
    report = json.dumps(evidence, indent=2) + '\n'
    (output / 'verification.json').write_text(report, encoding='utf-8')
    print(report, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'settings-dll', 'audio-dll', 'ffmpeg', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.build.resolve(), args.settings_dll.resolve(), args.audio_dll.resolve(),
           args.ffmpeg.resolve(), args.output.resolve())
