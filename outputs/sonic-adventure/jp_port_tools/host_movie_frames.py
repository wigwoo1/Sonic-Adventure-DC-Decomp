"""Stream local movie frames into a caller-owned Windows playback loop."""

from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile


MAX_FRAME_BYTES = 64 << 20


def read_frame(stream, size):
    pieces = bytearray()
    while len(pieces) < size:
        chunk = stream.read(size - len(pieces))
        if not chunk:
            if pieces:
                raise RuntimeError('The movie decoder ended inside a video frame.')
            return None
        pieces.extend(chunk)
    return bytes(pieces)


@contextmanager
def movie_frames(decoder, movie, width, height):
    if (type(width) is not int or type(height) is not int or
            not 1 <= width <= 8192 or not 1 <= height <= 8192 or
            width * height * 4 > MAX_FRAME_BYTES):
        raise ValueError('Movie dimensions exceed the frame memory limit.')
    if not Path(movie).is_file() or not Path(decoder).is_file():
        raise ValueError('Choose an existing movie and decoder.')
    # The caller selects output dimensions and supplies presentation timing.
    command = [str(decoder), '-nostdin', '-v', 'error', '-i', str(movie),
               '-map', '0:v:0', '-an', '-vf', f'scale={width}:{height}',
               '-pix_fmt', 'rgba', '-fps_mode', 'passthrough', '-f', 'rawvideo', 'pipe:1']
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)

        def frames():
            count = 0
            while True:
                frame = read_frame(process.stdout, width * height * 4)
                if frame is None:
                    status = process.wait(timeout=10)
                    if status:
                        errors.seek(0)
                        detail = errors.read(4096).decode(errors='replace')
                        raise RuntimeError(f'Movie video decoding failed ({status}). {detail}')
                    if not count:
                        raise RuntimeError('The movie contains no decoded video frames.')
                    return
                count += 1
                yield frame

        try:
            yield frames()
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            process.stdout.close()
