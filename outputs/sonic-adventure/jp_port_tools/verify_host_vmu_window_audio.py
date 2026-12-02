"""Check the Windows VMU window's audio, mute control, and save in one session."""

import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from build_native_aspect_window import sha

FRAMES = 384
RATE = 48000
CORE_RATE = 5464
SAVE_OFFSET = 0x18000
SAVE_BYTES = 128


def run(exe, *args):
    result = subprocess.run([str(exe), *map(str, args)], capture_output=True,
                            text=True, timeout=20)
    if result.returncode:
        raise RuntimeError(f'Window status {result.returncode}\n{result.stdout}\n{result.stderr[-4000:]}')
    return result.stdout


def verify_pcm(raw):
    samples = list(struct.iter_unpack('<ff', raw))
    # (period, frame position in this tone). The muted section advances A.
    expected = [(0, 0), (12, 0), (0, 0), (12, 2 * FRAMES), (18, 0), (0, 0)]
    if len(samples) != len(expected) * FRAMES:
        raise AssertionError('Unexpected frame count')
    peak = abs(samples[FRAMES][0])
    if not 0 < peak <= 0.11:
        raise AssertionError(f'Unexpected peak {peak}')
    for block, (period, offset) in enumerate(expected):
        for i in range(FRAMES):
            source_pos = (i + offset) * CORE_RATE // RATE
            expected_sample = 0 if not period else (
                -peak if source_pos % period < period // 2 else peak
            )
            if samples[block * FRAMES + i] != (expected_sample, expected_sample):
                raise AssertionError(f'PCM mismatch in block {block}, frame {i}')
    checksum = 14695981039346656037
    for byte in raw:
        checksum = ((checksum ^ byte) * 1099511628211) % (1 << 64)
    return f'{checksum:016x}'


def verify(exe, bmp):
    with tempfile.TemporaryDirectory(prefix='vmu-av-') as directory:
        root = Path(directory)
        pcm = root / 'window.f32'
        run(exe, '--seed-card', root)
        card = root / 'VMU_A1.VMU'
        before = card.read_bytes()
        output = run(exe, '--card-audio-test', root, pcm, bmp)
        checksum = verify_pcm(pcm.read_bytes())
        if not re.search(rf'VMU window consumed=2304 hash={checksum} hardware_muted=1$', output, re.M):
            raise AssertionError('Expected real muted WASAPI consumption and matching PCM hash')
        expected = before[:SAVE_OFFSET] + bytes([0x10]) * SAVE_BYTES + before[SAVE_OFFSET + SAVE_BYTES:]
        if card.read_bytes() != expected or 'Loaded buttons: 10' not in run(exe, '--inspect-card', root):
            raise AssertionError('Card did not round-trip the original button state')
        return dict(frames_consumed=2304, pcm_sha256=sha(pcm), wasapi_pcm_fnv64=checksum,
                    host_session_muted=True, soft_mute_preserved_phase=True,
                    lcd_checked=True, reopened_save_mask='10', fixture_bytes_outside_save_unchanged=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('bmp', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.exe.resolve(), args.bmp.resolve()), indent=2))
