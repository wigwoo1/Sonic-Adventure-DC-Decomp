"""Check emulated buzzer PCM against the known diagnostic tone schedule."""

import argparse
from pathlib import Path
import struct
import wave

RATE = 48000
SOURCE_RATE = 5464
SEGMENTS = ((12, 9600), (0, 4800), (18, 9600), (0, 4800))


def verify(raw, wav_path):
    frames = list(struct.iter_unpack('<ff', raw))
    if len(frames) != sum(length for _, length in SEGMENTS):
        raise ValueError('Unexpected stereo frame count')
    peak = 0.0
    start = 0
    for period, length in SEGMENTS:
        segment = frames[start:start + length]
        segment_peak = abs(segment[0][0])
        if period and not 0.0 < segment_peak <= 0.11:
            raise ValueError(f'Unexpected gain for period {period}: {segment_peak}')
        for i, (left, right) in enumerate(segment):
            position = i * SOURCE_RATE // RATE
            expected = 0.0 if not period else (
                -segment_peak if position % period < period // 2 else segment_peak
            )
            if left != expected or right != expected:
                raise ValueError(f'Unexpected stereo sample at frame {start + i}')
        peak = max(peak, segment_peak)
        start += length
    with wave.open(str(wav_path), 'wb') as wav:
        wav.setparams((2, 2, RATE, 0, 'NONE', 'not compressed'))
        wav.writeframes(b''.join(struct.pack('<hh', round(left * 32767), round(right * 32767))
                                for left, right in frames))
    print(f'All {len(frames)} stereo frames match the two tones and two silent intervals. Peak {peak:.6f}.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pcm', type=Path)
    parser.add_argument('wav', type=Path)
    args = parser.parse_args()
    verify(args.pcm.read_bytes(), args.wav)
