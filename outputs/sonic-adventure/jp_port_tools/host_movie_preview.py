"""Present local decoded video through the existing native DirectX window."""

import argparse
from contextlib import ExitStack
import ctypes as C
import hashlib
import json
from pathlib import Path
import time

from host_movie_frames import movie_frames
from host_preview_build import preview_libraries
from native_gpu_test_support import GPU, Failure, I, P, S, U
from native_packet_test_support import bind
from verify_native_gpu import png


def opening_display(frame):
    from PIL import Image

    if len(frame) != 320 * 448 * 4:
        raise ValueError('Opening display requires a 320 by 448 decoded frame.')
    source = Image.frombytes('RGBA', (320, 448), frame)
    # The original quad spans 638 pixels and samples 319 texels from 0.25.
    # Pillow uses pixel-center coordinates for this affine transform.
    image = source.transform((638, 448), Image.Transform.AFFINE,
                             (0.5, 0, 0.25, 0, 1, 0), Image.Resampling.BILINEAR)
    screen = Image.new('RGBA', (640, 480), (0, 0, 0, 255))
    screen.paste(image, (0, 16))
    return screen.tobytes()


def preview(build, decoder, movie, width, height, fps_num, fps_den, limit=None, capture=None,
            opening_geometry=False, audio_library=None, mute_audio=False):
    if fps_num <= 0 or fps_den <= 0 or (limit is not None and limit <= 0):
        raise ValueError('Frame rate and optional frame limit must be positive.')
    if opening_geometry and (width, height) != (320, 448):
        raise ValueError('Opening display requires 320 by 448 source dimensions.')
    output_width, output_height = (640, 480) if opening_geometry else (width, height)
    renderer, frames_library, _ = preview_libraries(build)
    frames_owner = C.CDLL(str(frames_library))
    gpu = GPU(renderer)
    window, failure = P(), Failure()
    open_window = bind(gpu.lib, 'jp_window_open', I, P, U, U, I, P, P)
    close_window = bind(gpu.lib, 'jp_window_close', None, P)
    pump = bind(gpu.lib, 'jp_window_pump', I, P)
    upload = bind(gpu.lib, 'jp_window_upload', I, P, P, S, P)
    present = bind(gpu.lib, 'jp_window_present', I, P, U, P)
    readback = bind(gpu.lib, 'jp_window_readback', I, P, P, S, P)
    count = 0
    captured = False
    digest = hashlib.sha256()
    start = None
    resources = ExitStack()
    audio_clock = None
    try:
        if open_window(gpu.handle, output_width, output_height, 1, C.byref(window), C.byref(failure)):
            raise RuntimeError('Could not open the native movie window.')
        with movie_frames(decoder, movie, width, height) as frames:
            for frame in frames:
                if start is None:
                    if audio_library is not None:
                        from host_movie_clock import MovieAudioClock
                        audio_clock = resources.enter_context(
                            MovieAudioClock(audio_library, decoder, movie, muted=mute_audio))
                    start = time.perf_counter()
                deadline = start + count * fps_den / fps_num
                target_time = count * fps_den / fps_num
                while ((audio_clock.seconds() < target_time) if audio_clock is not None
                       else (time.perf_counter() < deadline)):
                    if not pump(window):
                        return dict(presents=count, closed=True, audio_enabled=False)
                    time.sleep(0.002)
                if not pump(window):
                    break
                if opening_geometry:
                    frame = opening_display(frame)
                if upload(window, C.c_char_p(frame), len(frame), C.byref(failure)):
                    raise RuntimeError('Movie frame upload failed.')
                if capture is not None and not captured and (limit is None or count + 1 == limit):
                    pixels = C.create_string_buffer(len(frame))
                    if readback(window, pixels, len(frame), C.byref(failure)):
                        raise RuntimeError('Movie backbuffer readback failed.')
                    if pixels.raw != frame:
                        raise RuntimeError('Movie backbuffer pixels differ from the decoded frame.')
                    png(capture, output_width, output_height, pixels.raw)
                    captured = True
                if present(window, 0, C.byref(failure)):
                    raise RuntimeError('Movie frame presentation failed.')
                digest.update(frame)
                count += 1
                if limit is not None and count == limit:
                    break
        if audio_clock is not None and limit is None:
            info = audio_clock.pump()
            while (not audio_clock.ended or info.consumed < info.submitted) and pump(window):
                time.sleep(0.002)
                info = audio_clock.pump()
        return dict(presents=count, frame_size=[output_width, output_height], fps=[fps_num, fps_den],
                    elapsed_seconds=time.perf_counter() - start if start is not None else 0,
                    submitted_rgba_sha256=digest.hexdigest(), capture_pixels_verified=captured,
                    audio_enabled=audio_clock is not None,
                    audio=audio_clock.summary() if audio_clock is not None else None, playable=False)
    finally:
        resources.close()
        if window:
            close_window(window)
        gpu.close(gpu.handle)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'decoder', 'movie'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--width', type=int, required=True)
    parser.add_argument('--height', type=int, required=True)
    parser.add_argument('--fps-num', type=int, default=30000)
    parser.add_argument('--fps-den', type=int, default=1001)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--capture', type=Path)
    parser.add_argument('--opening-geometry', action='store_true')
    parser.add_argument('--audio-library', type=Path)
    parser.add_argument('--mute-audio', action='store_true')
    args = parser.parse_args()
    print(json.dumps(preview(args.build, args.decoder, args.movie, args.width, args.height,
                             args.fps_num, args.fps_den, args.limit, args.capture,
                             args.opening_geometry, args.audio_library, args.mute_audio), indent=2))
