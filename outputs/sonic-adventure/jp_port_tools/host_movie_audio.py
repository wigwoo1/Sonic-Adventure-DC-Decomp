"""Decode local Sofdec audio into bounded stereo float PCM blocks."""

from contextlib import contextmanager
import ctypes as C
from pathlib import Path
import subprocess
import tempfile


@contextmanager
def movie_audio(decoder, movie, block_frames=1024):
    if type(block_frames) is not int or not 1 <= block_frames <= 8192:
        raise ValueError('Choose an audio block size between 1 and 8192 frames.')
    if not Path(movie).is_file() or not Path(decoder).is_file():
        raise ValueError('Choose an existing movie and decoder.')
    command = [str(decoder), '-nostdin', '-v', 'error', '-c:a', 'adpcm_adx', '-i', str(movie),
               '-map', '0:a:0', '-vn', '-ac', '2', '-ar', '48000',
               '-f', 'f32le', 'pipe:1']
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)

        def blocks():
            total = 0
            while True:
                data = bytearray()
                while len(data) < block_frames * 8:
                    chunk = process.stdout.read(block_frames * 8 - len(data))
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) % 8:
                    raise RuntimeError('The movie decoder ended inside a stereo audio frame.')
                if data:
                    total += len(data) // 8
                    yield (C.c_float * (len(data) // 4)).from_buffer_copy(data)
                if len(data) < block_frames * 8:
                    status = process.wait(timeout=10)
                    if status:
                        errors.seek(0)
                        detail = errors.read(4096).decode(errors='replace')
                        raise RuntimeError(f'Movie audio decoding failed ({status}). {detail}')
                    if not total:
                        raise RuntimeError('The movie contains no decoded audio frames.')
                    return

        try:
            yield blocks()
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            process.stdout.close()
