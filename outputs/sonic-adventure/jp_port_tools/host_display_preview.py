"""Launch the Windows display host with a local catalog and an authored test frame."""

import argparse
from contextlib import ExitStack, contextmanager
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import sys
import time

from hd_texture_catalog import TextureCatalog
from host_display_panel import SettingsStore
from host_display_runtime import OutputResizeError
from host_live_subtitles import LiveSubtitleSelection
from host_preview_audio_mix import PreviewAudioMixer
from host_preview_build import preview_libraries, read_manifest, sha256
from host_preview_input_map import InputMap, PAD_A, PAD_START, PAD_LEFT, PAD_RIGHT
from host_subtitles import SubtitleGeometry, SubtitleTrack, read_language_preference, select_subtitle_track
from host_try_present_runtime import TryPresentRuntime
from host_vmu_round_trip import VmuRoundTrip
from host_voice_cues import VOICE_QUEUE_FRAMES, VoiceTimeline, load_voices
from host_waitable_display_runtime import WaitableDisplayRuntime
from host_windows_audio import ResetCue, WindowsAudio
from host_windows_input import WindowsInput, preview_window_handle
from native_gpu_test_support import Config, Failure, I, P, S, U
from native_packet_test_support import bind
from verify_native_gpu import png
from verify_native_paced_presentation import TriangleQueue
from verify_native_texture_quality import checkerboard_frame


POSITION_SCALE = 512
RESTORE_WINDOW_FLAGS = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
PHASE_DENOMINATOR = 1_000_000_000


class SettingsWatch:
    """Reload complete saves at display-loop boundaries."""

    def __init__(self, path):
        self.path = path
        self.hwnd = None
        user = C.WinDLL('user32', use_last_error=True)
        self.get_rect = bind(user, 'GetWindowRect', W.BOOL, W.HWND, C.POINTER(W.RECT))
        self.set_pos = bind(user, 'SetWindowPos', W.BOOL, W.HWND, W.HWND, I, I, I, I, U)
        self.revision = self.file_revision()
        self.reported_error = None
        self.next_check = 0
        self.reloads = 0
        self.rejected_resizes = 0

    def window_bounds(self):
        rect = W.RECT()
        if not self.get_rect(self.hwnd, C.byref(rect)):
            raise C.WinError(C.get_last_error())
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def file_revision(self):
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return None
        return stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size

    def poll(self, display):
        now = time.monotonic()
        if now < self.next_check:
            return
        self.next_check = now + 0.25
        revision = None
        try:
            revision = self.file_revision()
            if revision is None or revision == self.revision:
                return
            pending = display.store.load()
            if self.file_revision() != revision:
                return
        except (OSError, ValueError) as error:
            problem = revision, str(error)
            if problem != self.reported_error:
                print(f'Display settings reload deferred. {error}', file=sys.stderr, flush=True)
                self.reported_error = problem
            return
        bounds = self.window_bounds()
        try:
            display.apply(pending)
        except OutputResizeError as error:
            # The DXGI resize failed with the old buffer still active. Restore the window chrome.
            if (self.window_bounds() != bounds and
                    not self.set_pos(self.hwnd, None, *bounds, RESTORE_WINDOW_FLAGS)):
                raise C.WinError(C.get_last_error()) from error
            self.revision = revision
            self.reported_error = None
            self.rejected_resizes += 1
            print(f'Display resize rejected. Previous settings remain active. {error}',
                  file=sys.stderr, flush=True)
            return
        self.revision = revision
        self.reported_error = None
        self.reloads += 1
        print('Display settings and HD catalog reloaded.', file=sys.stderr, flush=True)


class MovingTriangle:
    """Keep one retained pose until its simulation tick or visual position changes."""

    def __init__(self, queue, display):
        self.queue = queue
        self.display = display
        self.frame = None
        self.step = None
        self.pose = None
        self.captured = 0
        self.interpolated_frames = 0

    def acquire(self, step, offset=None, rectangles=(), pose_step=None):
        pose = step, pose_step, offset
        if self.pose != pose:
            if self.step == step:
                self.interpolated_frames += 1
            self.close()
            self.frame = self.queue.capture(step if pose_step is None else pose_step, offset, rectangles)
            self.step = step
            self.pose = pose
            self.captured += 1
        return self.frame

    def close(self):
        if self.frame is not None:
            self.display.forget_frame(self.frame)
            if self.queue.release(self.frame):
                raise RuntimeError('Could not retire the moving preview frame')
            self.frame = self.step = self.pose = None


class PreviewControls:
    def __init__(self, device, reset_cue=None, start_vmu=None, *, mapping=InputMap()):
        self.device = device
        self.mapping = mapping
        self.reset_cue = reset_cue
        self.start_vmu = start_vmu
        self.position = 0
        self.previous_position = 0
        self.reset_presses = 0

    def advance(self, steps):
        for _ in range(steps):
            self.previous_position = self.position
            pad = self.device.next_pad()
            if self.start_vmu is not None and pad.press & self.mapping.vmu:
                self.start_vmu()
            if pad.press & self.mapping.reset:
                self.previous_position = self.position = 0
                self.reset_presses += 1
                if self.reset_cue is not None:
                    self.reset_cue.trigger()
                continue
            axis = self.mapping.horizontal(pad)
            limit = 8 * POSITION_SCALE
            self.position = min(limit, max(-limit, self.position + axis))

    def visual_offset(self, fraction):
        return (self.previous_position + (self.position - self.previous_position) * fraction) / POSITION_SCALE


@contextmanager
def open_display(renderer, frames, store, catalog, *, present_mode='waitable', window_max_size=None):
    """Own the native device, window and display session on the caller's thread."""
    settings = store.load()
    video = C.CDLL(str(renderer))
    if window_max_size is not None and not hasattr(video, 'jp_window_set_client_limit'):
        raise ValueError('Choose a renderer built with Windows client limit support.')
    open_device = bind(video, 'jp_gpu_open', I, P, P)
    close_device = bind(video, 'jp_gpu_close', None, P)
    modes = {'waitable': ('jp_window_open_waitable', WaitableDisplayRuntime),
             'buffered': ('jp_window_open', TryPresentRuntime)}
    window_entry, runtime = modes[present_mode]
    open_window = bind(video, window_entry, I, P, U, U, I, P, P)
    close_window = bind(video, 'jp_window_close', None, P)
    device, window, failure = P(), P(), Failure()

    with ExitStack() as cleanup:
        code = open_device(C.byref(device), C.byref(failure))
        if code:
            raise RuntimeError(f'Could not open Direct3D ({code}, {failure.hresult:#x})')
        cleanup.callback(close_device, device)
        code = open_window(device, settings.output_width, settings.output_height, 1,
                           C.byref(window), C.byref(failure))
        if code:
            raise RuntimeError(f'Could not open the preview window ({code}, {failure.hresult:#x})')
        cleanup.callback(close_window, window)
        if window_max_size is not None:
            set_limit = bind(video, 'jp_window_set_client_limit', I, P, U, U, P)
            code = set_limit(window, *window_max_size, C.byref(failure))
            if code:
                raise RuntimeError(f'Could not size the preview window ({code}, {failure.hresult:#x})')
        display = cleanup.enter_context(runtime(
            window, renderer, frames, store, 60, catalog, target_budget=80 << 20,
            cache_budget=32 << 20, catalog_budget=16 << 20, texture_pool_budget=32 << 20))
        yield display, video


def run_preview(build, settings_dll, settings, catalog_dir, limit=None, capture=None, jobs=None, *,
                watch=False, motion=False, seconds=None, input_dll=None, input_source=None,
                audio_dll=None, mute_audio=False, vmu_config=None, subtitle_track=None, subtitle_font=None,
                voice_ffmpeg=None, present_mode='waitable', interpolate_motion=False,
                subtitle_library=None, subtitle_language=None, watch_language=False, input_map=None,
                catalog_action_build=None, window_max_size=None):
    if catalog_action_build is not None:
        motion = True
    if present_mode not in ('waitable', 'buffered'):
        raise ValueError('Choose waitable or buffered presentation.')
    if window_max_size is not None and (len(window_max_size) != 2 or
            any(type(dimension) is not int or not 1 <= dimension <= 8192 for dimension in window_max_size)):
        raise ValueError('The window size limit needs two dimensions between 1 and 8192.')
    if input_dll is not None and not motion:
        raise ValueError('Windows input requires the moving triangle preview.')
    if input_map is not None and input_dll is None:
        raise ValueError('A preview input map requires --input-dll and --motion.')
    mapping = InputMap.read(input_map) if input_map is not None else InputMap()
    if interpolate_motion and not motion:
        raise ValueError('Visual interpolation requires the moving triangle preview.')
    if vmu_config is not None and input_dll is None:
        raise ValueError('The VMU handoff requires Windows input.')
    if subtitle_track is not None and subtitle_library is not None:
        raise ValueError('Choose one subtitle track or a subtitle library.')
    if (subtitle_language is not None or watch_language) and subtitle_library is None:
        raise ValueError('Subtitle language selection requires a local subtitle library.')
    if (subtitle_track is not None or subtitle_library is not None) and not motion:
        raise ValueError('Subtitles require the moving triangle preview.')
    subtitles = None
    if subtitle_track is not None or subtitle_library is not None:
        font = subtitle_font or Path(os.environ['SystemRoot']) / 'Fonts' / 'segoeui.ttf'
        if subtitle_library is not None and subtitle_language is None:
            subtitle_language = read_language_preference(settings)
        track = (select_subtitle_track(subtitle_library, subtitle_language) if subtitle_library is not None
                 else SubtitleTrack(subtitle_track))
        subtitles = SubtitleGeometry(track, font)
    clips = load_voices(subtitles.track, voice_ffmpeg) if audio_dll is not None and subtitles is not None else {}
    if audio_dll is not None and input_dll is None and not clips and not watch_language:
        raise ValueError('Preview audio requires a voiced subtitle track or Windows input.')
    vmu = VmuRoundTrip.from_config(vmu_config) if vmu_config is not None else None
    vmu_simulation_steps = 0
    renderer, frames, bundle_settings = preview_libraries(build)
    if catalog_action_build is not None:
        scene_build = read_manifest(catalog_action_build / 'build_verification.json')
        frame_path = scene_build.get('frames_DLL')
        if not isinstance(frame_path, str) or 'simple_sdk' not in scene_build:
            raise ValueError('Choose a native frame build with catalog action support.')
        frames = Path(frame_path)
        if sha256(frames) != scene_build.get('frames_DLL_sha256'):
            raise ValueError('The catalog action frame library hash does not match its build.')
    if settings_dll is None:
        settings_dll = bundle_settings
    if settings_dll is None:
        raise ValueError('--settings-dll is required when using a renderer build directly.')
    store = SettingsStore(settings_dll, settings)
    watcher = SettingsWatch(settings) if watch else None
    catalog = TextureCatalog(catalog_dir)
    config = Config.make()
    config.budget = 384 << 20
    simulation_steps = presents = hd_uploads = uploaded_texels = presentation_intervals = 0
    presentation_batches = 0
    client_dimensions = None
    last = None
    capture_step = None
    capture_pose_step = None
    controls = None
    input_summary = None
    audio_summary = None
    voices = None
    mixer = None
    startup_render_ns = None
    language_changes = []

    def advance(steps):
        nonlocal simulation_steps
        if mixer is not None:
            for _ in range(steps):
                controls.advance(1)
                simulation_steps += 1
                voices.advance(simulation_steps)
                mixer.render()
            return
        if controls is not None:
            controls.advance(steps)
        simulation_steps += steps
        if voices is not None:
            voices.advance(simulation_steps)

    with (checkerboard_frame(frames) as (source, frame),
          open_display(renderer, source.dll, store, catalog, present_mode=present_mode,
                       window_max_size=window_max_size) as session,
          ExitStack() as cleanup):
        display, video = session
        hwnd = preview_window_handle() if watch or input_dll is not None else None
        if watcher is not None:
            watcher.hwnd = hwnd
        live_subtitles = None
        if watch_language:
            live_subtitles = LiveSubtitleSelection(subtitle_library, settings,
                                                    audio=audio_dll is not None, ffmpeg=voice_ffmpeg)
            cleanup.callback(live_subtitles.close)
        if catalog_action_build is not None:
            from host_catalog_action_preview import catalog_action_scene
            module = bind(C.WinDLL('kernel32'), 'GetModuleHandleW', P, W.LPCWSTR)
            if module(frames.name) != source.dll._handle:
                raise RuntimeError('Start the catalog scene in a fresh preview process.')
            if not hasattr(source.dll, 'jp_simple_model_catalog_capture'):
                raise ValueError('The frame build needs native catalog capture support.')
            frame_queue = cleanup.enter_context(catalog_action_scene(source.dll))
        else:
            frame_queue = TriangleQueue(source.dll) if motion else None
        triangle = MovingTriangle(frame_queue, display) if motion else None
        if triangle is not None:
            cleanup.callback(triangle.close)
        audio = None
        cue = None
        if audio_dll is not None:
            capacity = VOICE_QUEUE_FRAMES if clips or watch_language else 8192
            audio = cleanup.enter_context(WindowsAudio(audio_dll, muted=mute_audio, capacity_frames=capacity))
            if clips or watch_language:
                if input_dll is not None:
                    mixer = PreviewAudioMixer(audio)
                    cue = ResetCue(mixer.effects)
                voices = VoiceTimeline(subtitles.track, clips, mixer.voice if mixer is not None else audio)
            else:
                cue = ResetCue(audio)
        if input_dll is not None:
            device = cleanup.enter_context(WindowsInput(input_dll, hwnd, input_source))
            controls = PreviewControls(device, cue, vmu.start_from_preview if vmu is not None else None,
                                       mapping=mapping)

        def acquire():
            if triangle is None:
                return frame.value
            offset = controls.position / POSITION_SCALE if controls is not None else None
            pose_step = None
            if interpolate_motion:
                fraction = display.clock.timing.simulation_phase / PHASE_DENOMINATOR
                pose_step = max(0, simulation_steps - 1 + fraction)
                if controls is not None:
                    offset = controls.visual_offset(fraction)
            rectangles = subtitles.rectangles_at(simulation_steps) if subtitles is not None else ()
            return triangle.acquire(simulation_steps, offset, rectangles, pose_step)

        if jobs is not None:
            job_frame = acquire() if catalog_action_build is not None else frame.value
            exported = display.capture_texture_jobs(job_frame, config, jobs)
            if not exported or any(row['status'] not in ('exported', 'reused') for row in exported):
                raise RuntimeError(f'Could not export the preview texture job ({exported})')
        if voices is not None:
            # Prepare the first caption, frame, and GPU state before any cue goes live.
            warm_start = time.perf_counter_ns()
            display.render(acquire(), config)
            startup_render_ns = time.perf_counter_ns() - warm_start
        if not display.clock_rebase(C.byref(display.clock)):
            raise RuntimeError('Could not start the preview sample clock')
        origin, frequency = display.clock.last_counter, display.clock.frequency
        if voices is not None:
            voices.advance(0)
            if mixer is not None:
                mixer.render()
        elapsed_counter = 0
        window_closed = False
        while ((limit is None or presents < limit) and
               (seconds is None or elapsed_counter < seconds * frequency)):
            if watcher is not None:
                watcher.poll(display)
            if live_subtitles is not None:
                update = live_subtitles.poll()
                if update is not None:
                    requested, track, updated_clips = update
                    subtitle_language = requested
                    if track.language != subtitles.track.language:
                        if voices is not None:
                            next_audio_tick = simulation_steps + int(mixer is not None)
                            voices.switch_track(track, updated_clips, next_audio_tick)
                        subtitles.track = track
                        triangle.close()
                        display.pending_presentation = None
                        language_changes.append(dict(requested=requested, language=track.language, tick=simulation_steps))
                        print(f'Preview language changed to {track.language}.', file=sys.stderr, flush=True)
            outcome = display.step(advance, acquire, config)
            if outcome is None:
                window_closed = True
                break
            batch, presentation = outcome
            presentation_intervals += batch.presentation_intervals
            presentation_batches += bool(batch.presentation_intervals)
            elapsed_counter = display.clock.last_counter - origin
            if vmu is not None and vmu.active:
                vmu_simulation_steps += batch.simulation_steps
                vmu.pump_from_preview()
            if presentation is not None:
                if watcher is not None and presents == 0:
                    print('Preview is watching for display settings saves.', file=sys.stderr, flush=True)
                if watch_language and presents == 0:
                    print('Preview is watching for language changes.', file=sys.stderr, flush=True)
                last = presentation
                presents += 1
                hd_uploads += presentation.hd_uploads
                uploaded_texels += presentation.uploaded_texels
        if limit is not None and presents < limit:
            raise RuntimeError(f'The window closed after {presents} of {limit} requested Presents.')
        if seconds is not None and elapsed_counter < seconds * frequency:
            raise RuntimeError('The window closed before the timed preview sample finished.')
        current = display.settings
        settings_summary = dict(output=[current.output_width, current.output_height],
                                fps=current.fps, texture_percent=current.texture_percent,
                                hd_enabled=bool(current.hd_textures))
        if controls is not None:
            info = controls.device.info()
            input_summary = dict(polls=info.polls, source_kind=info.source_kind,
                                 reset_presses=controls.reset_presses,
                                 position_units=controls.position)
        if capture is not None:
            # Draw again because Present may discard the last swapchain backbuffer.
            display.render(acquire(), config)
            capture_step = triangle.step if triangle is not None else None
            capture_pose_step = triangle.pose[1] if interpolate_motion else None
            width, height = settings_summary['output']
            pixels, failure = C.create_string_buffer(width * height * 4), Failure()
            read = bind(video, 'jp_window_readback', I, P, P, S, P)
            if read(display.window, pixels, len(pixels), C.byref(failure)):
                raise RuntimeError(f'Could not read the preview backbuffer ({failure.hresult:#x})')
            png(capture, width, height, pixels.raw)
        if mixer is not None:
            mixer.finish()
            audio_summary = dict(accepted_cues=cue.accepted, dropped_cues=cue.dropped,
                                 voice_cues=voices.events, dropped_voice_cues=voices.dropped,
                                 mixed_overlap_frames=mixer.overlap, dropped_mix_frames=mixer.dropped,
                                 **audio.summary())
        elif cue is not None:
            audio_summary = cue.finish()
        elif voices is not None:
            audio_summary = voices.finish()
        if voices is not None and watch_language:
            audio_summary['discarded_frames'] = audio.info().discarded
        identity_stats = display.texture_reader.identity_stats() if display.texture_reader is not None else None
        pacing = dict(due_batches=presentation_batches,
                      coalesced_intervals=presentation_intervals - presentation_batches,
                      swapchain_busy=display.busy_attempts, window_occluded=display.occluded_attempts,
                      queue_not_ready=getattr(display, 'queue_not_ready', 0))
        if window_max_size is not None and not window_closed:
            client_size = bind(video, 'jp_window_client_size', I, P, C.POINTER(U), C.POINTER(U))
            width, height = U(), U()
            if client_size(display.window, C.byref(width), C.byref(height)):
                raise RuntimeError('Could not read the preview window size.')
            client_dimensions = [width.value, height.value]

    report = dict(presents=presents, simulation_steps=simulation_steps, settings=settings_summary,
                  hd_uploads=hd_uploads, uploaded_texels=uploaded_texels, playable=False,
                  present_mode=present_mode, presentation_pacing=pacing)
    if client_dimensions is not None:
        report['window_client_size'] = client_dimensions
    if identity_stats is not None and identity_stats['hashes']:
        report['hd_texture_identities'] = identity_stats
    if seconds is not None:
        report.update(elapsed_ns=elapsed_counter * 1_000_000_000 // frequency,
                      presentation_intervals=presentation_intervals)
    if triangle is not None:
        report.update(motion_frames_captured=triangle.captured, capture_simulation_step=capture_step,
                      all_native_frames_released=triangle.queue.live_frames() == 0)
        if interpolate_motion:
            report.update(interpolated_substep_frames=triangle.interpolated_frames,
                          capture_pose_step=capture_pose_step)
    if catalog_action_build is not None:
        report['catalog_action_scene'] = True
    if input_summary is not None:
        report['input'] = input_summary
    if audio_summary is not None:
        report['audio'] = dict(audio_summary, worker_closed=audio.closed)
    if startup_render_ns is not None:
        report['audio']['startup_render_ns'] = startup_render_ns
    if watcher is not None:
        report['settings_reloads'] = watcher.reloads
        report['settings_resize_rejections'] = watcher.rejected_resizes
    if vmu is not None:
        if vmu.active:
            print('Waiting for the VMU widget to return the card.', file=sys.stderr, flush=True)
        returned = vmu.wait_from_preview()
        report['vmu'] = dict(simulation_steps_during_handoff=vmu_simulation_steps, returned=returned,
                             visits=vmu.returns)
        if vmu.preview_errors:
            report['vmu']['errors'] = vmu.preview_errors
    if subtitles is not None:
        cue = subtitles.track.cue_at(capture_step if capture_step is not None else simulation_steps)
        report['subtitles'] = dict(language=subtitles.track.language,
                                   active_bounds=[cue.start_tick, cue.end_tick] if cue is not None else None)
        if subtitle_library is not None:
            report['subtitles']['requested_language'] = subtitle_language
        if watch_language:
            report['subtitles']['language_changes'] = language_changes
    if last is not None:
        report.update(content=last.content, render_size=[last.report.width, last.report.height],
                      texture_bindings=last.report.shader_texture_bindings,
                      sampler_bindings=last.report.shader_sampler_bindings,
                      fallbacks=[item.reason for item in last.hd_fallbacks])
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'settings', 'catalog'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--settings-dll', type=Path, help='settings library for a renderer build')
    limits = parser.add_mutually_exclusive_group()
    limits.add_argument('--presents', type=int, help='close after this number of accepted Presents')
    limits.add_argument('--seconds', type=int, help='close after a timed display sample')
    parser.add_argument('--capture', type=Path, help='write a PNG before closing at the sample limit')
    parser.add_argument('--export-jobs', type=Path, help='export the authored texture as a local SUPIR job')
    parser.add_argument('--watch', action='store_true', help='apply display panel saves while the preview runs')
    parser.add_argument('--motion', action='store_true', help='move the authored triangle at a fixed simulation rate')
    parser.add_argument('--catalog-action-build', type=Path, help='show the authored native catalog hierarchy')
    parser.add_argument('--window-max-size', nargs=2, type=int, metavar=('WIDTH', 'HEIGHT'),
                        help='fit the preview window while preserving the output resolution')
    parser.add_argument('--interpolate-motion', action='store_true',
                        help='interpolate displayed motion between completed simulation ticks')
    parser.add_argument('--present-mode', choices=('waitable', 'buffered'), default='waitable',
                        help='select the DXGI presentation queue mode')
    parser.add_argument('--input-dll', type=Path, help='control the moving triangle using the Windows input DLL')
    parser.add_argument('--input-map', type=Path, help='apply a local preview action mapping')
    parser.add_argument('--audio-dll', type=Path, help='play local subtitle voices and the triangle reset cue')
    parser.add_argument('--voice-ffmpeg', type=Path, help='FFmpeg executable for local ADX voice clips')
    parser.add_argument('--mute-audio', action='store_true', help='mute this preview audio session')
    parser.add_argument('--vmu-config', type=Path, help='enable the preview action that opens the local VMU widget')
    subtitle_source = parser.add_mutually_exclusive_group()
    subtitle_source.add_argument('--subtitle-track', type=Path, help='display a local UTF-8 subtitle timeline')
    subtitle_source.add_argument('--subtitle-library', type=Path, help='choose a locale from a local track library')
    parser.add_argument('--subtitle-language', help='language to request from the local subtitle library')
    parser.add_argument('--watch-language', action='store_true', help='apply local language changes while running')
    parser.add_argument('--subtitle-font', type=Path, help='use a local font for the subtitle track')
    args = parser.parse_args()
    if args.presents is not None and args.presents < 1:
        parser.error('--presents must be positive')
    if args.seconds is not None and args.seconds < 1:
        parser.error('--seconds must be positive')
    if args.capture is not None and ((args.presents is None and args.seconds is None) or args.capture.exists()):
        parser.error('--capture requires a sample limit and a new PNG path')
    if args.motion and args.catalog_action_build is None and args.export_jobs is not None:
        parser.error('--export-jobs requires a textured preview')
    if args.mute_audio and args.audio_dll is None:
        parser.error('--mute-audio requires --audio-dll')
    has_subtitles = args.subtitle_track is not None or args.subtitle_library is not None
    if args.voice_ffmpeg is not None and (args.audio_dll is None or not has_subtitles):
        parser.error('--voice-ffmpeg requires --audio-dll and a subtitle track or library')
    if args.subtitle_font is not None and not has_subtitles:
        parser.error('--subtitle-font requires a subtitle track or library')
    if (args.subtitle_language is not None or args.watch_language) and args.subtitle_library is None:
        parser.error('Language selection requires --subtitle-library')
    try:
        settings_dll = args.settings_dll.resolve() if args.settings_dll is not None else None
        report = run_preview(args.build.resolve(), settings_dll, args.settings.resolve(),
                             args.catalog.resolve(), args.presents, args.capture, args.export_jobs, watch=args.watch,
                             motion=args.motion, seconds=args.seconds, input_dll=args.input_dll,
                             audio_dll=args.audio_dll, mute_audio=args.mute_audio, vmu_config=args.vmu_config,
                             subtitle_track=args.subtitle_track, subtitle_font=args.subtitle_font,
                             subtitle_library=args.subtitle_library, subtitle_language=args.subtitle_language,
                             watch_language=args.watch_language,
                             voice_ffmpeg=args.voice_ffmpeg, present_mode=args.present_mode,
                             interpolate_motion=args.interpolate_motion, input_map=args.input_map,
                             catalog_action_build=args.catalog_action_build, window_max_size=args.window_max_size)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(report, indent=2))
