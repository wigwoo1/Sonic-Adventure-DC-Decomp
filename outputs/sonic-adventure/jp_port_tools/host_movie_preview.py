"""Present local decoded video through the existing native DirectX window."""

import argparse
from contextlib import ExitStack
import ctypes as C
import hashlib
import json
from pathlib import Path
import time

from host_movie_frames import movie_frames
from host_movie_window import MovieWindow
from native_gpu_test_support import Failure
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
            opening_geometry=False, audio_library=None, mute_audio=False,
            fade_build=None, fade_frame=None, input_library=None, input_source=None,
            display=None, input_device=None):
    if fps_num <= 0 or fps_den <= 0 or (limit is not None and limit <= 0):
        raise ValueError('Frame rate and optional frame limit must be positive.')
    if opening_geometry and (width, height) != (320, 448):
        raise ValueError('Opening display requires 320 by 448 source dimensions.')
    output_width, output_height = (640, 480) if opening_geometry else (width, height)
    fades = None
    if fade_build is not None:
        if fade_frame is None or (fps_num, fps_den) != (30000, 1001):
            raise ValueError('Opening fades require a fade frame and 30000/1001 timing.')
        from host_movie_fades import MovieFades
        fades = MovieFades(fade_build, 1, fade_frame)
    elif fade_frame is not None:
        raise ValueError('Choose a fade build with the fade frame.')
    if input_library is not None and input_device is not None:
        raise ValueError('Choose an owned or borrowed input provider, not both.')
    if (input_library is not None or input_device is not None) and fades is None:
        raise ValueError('Opening Start input requires the original fade provider.')
    owned_display = display is None
    if display is not None and (display.closed or
                               (display.width, display.height) != (output_width, output_height)):
        raise ValueError('The borrowed movie window must be live and match output dimensions.')
    if owned_display:
        display = MovieWindow(build, output_width, output_height)
    window, failure = display.window, Failure()
    pump, upload, present, readback = display.pump, display.upload, display.present, display.readback
    count = 0
    captured = False
    closed = False
    digest = hashlib.sha256()
    start = None
    resources = ExitStack()
    audio_clock = None
    movie_input = input_device
    maximum_lateness = 0.0
    late_frames = 0
    rendering_seconds = 0.0
    try:
        if input_library is not None:
            from host_windows_input import WindowsInput, preview_window_handle
            movie_input = resources.enter_context(
                WindowsInput(input_library, preview_window_handle(), source=input_source))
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
                    closed = True
                    break
                playback_time = (audio_clock.seconds() if audio_clock is not None
                                 else time.perf_counter() - start)
                lateness = max(0.0, playback_time - target_time)
                maximum_lateness = max(maximum_lateness, lateness)
                late_frames += lateness > fps_den / fps_num
                render_start = time.perf_counter()
                if opening_geometry:
                    frame = opening_display(frame)
                if fades is not None:
                    start_pressed = bool(movie_input.next_pad().press & 8) if movie_input else False
                    frame = fades.apply(frame, output_width, output_height, count,
                                        count * fps_den * 100 // fps_num, start_pressed)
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
                rendering_seconds += time.perf_counter() - render_start
                count += 1
                if fades is not None and fades.finished:
                    break
                if limit is not None and count == limit:
                    break
        if audio_clock is not None and limit is None and not closed and not (fades and fades.finished):
            info = audio_clock.pump()
            while not audio_clock.ended or info.consumed < info.submitted:
                if not pump(window):
                    closed = True
                    break
                time.sleep(0.002)
                info = audio_clock.pump()
        return dict(presents=count, closed=closed, frame_size=[output_width, output_height], fps=[fps_num, fps_den],
                    window_identity=window.value, borrowed_window=not owned_display,
                    elapsed_seconds=time.perf_counter() - start if start is not None else 0,
                    rendering_seconds=rendering_seconds, late_frames=late_frames,
                    maximum_lateness_seconds=maximum_lateness,
                    submitted_rgba_sha256=digest.hexdigest(), capture_pixels_verified=captured,
                    audio_enabled=audio_clock is not None,
                    audio=audio_clock.summary() if audio_clock is not None else None,
                    fades=fades.summary() if fades is not None else None, playable=False)
    finally:
        try:
            resources.close()
        finally:
            if owned_display:
                display.close()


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
    parser.add_argument('--fade-build', type=Path)
    parser.add_argument('--fade-frame', type=int)
    parser.add_argument('--input-library', type=Path)
    args = parser.parse_args()
    print(json.dumps(preview(args.build, args.decoder, args.movie, args.width, args.height,
                             args.fps_num, args.fps_den, args.limit, args.capture,
                             args.opening_geometry, args.audio_library, args.mute_audio,
                             args.fade_build, args.fade_frame, args.input_library), indent=2))
