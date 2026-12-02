"""Convert a local plain-caption WebVTT file to a preview subtitle track."""

import argparse
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from host_subtitles import MAX_TRACK_BYTES, SubtitleTrack


TICKS_PER_SECOND = 60
STAMP = r'(?:[0-9]{2,6}:)?[0-5][0-9]:[0-5][0-9]\.[0-9]{3}'
TIMING = re.compile(rf'({STAMP})[ \t]+-->[ \t]+({STAMP})[ \t]*')
HEADER = re.compile(r'WEBVTT(?:[ \t][^\n]*)?')


def milliseconds(timestamp):
    whole, fraction = timestamp.split('.')
    total_seconds = 0
    for field in whole.split(':'):
        total_seconds = total_seconds * 60 + int(field)
    return total_seconds * 1000 + int(fraction)


def first_tick(time_ms):
    return (time_ms * TICKS_PER_SECOND + 999) // 1000


def read_cues(path):
    with path.open('rb') as stream:
        data = stream.read(MAX_TRACK_BYTES + 1)
    if len(data) > MAX_TRACK_BYTES:
        raise ValueError('The input WebVTT exceeds 512 KiB.')
    text = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n').rstrip('\n')
    header, *blocks = re.split(r'\n(?:[ \t]*\n)+', text)
    if not HEADER.fullmatch(header) or '-->' in header:
        raise ValueError('Expected a WEBVTT header followed by a blank line.')

    cues = []
    identifiers = set()
    previous_end = 0
    for index, block in enumerate(blocks, 1):
        lines = block.split('\n')
        if re.match(r'NOTE(?:[ \t]|$)', lines[0]):
            continue
        if lines[0] in ('STYLE', 'REGION'):
            raise ValueError(f'Block {index} uses unsupported WebVTT styling or positioning.')
        if '-->' not in lines[0] and len(lines) > 1:
            identifier = lines.pop(0)
            if identifier in identifiers:
                raise ValueError(f'Block {index} repeats cue identifier {identifier!r}.')
            identifiers.add(identifier)
        timing = TIMING.fullmatch(lines.pop(0))
        if timing is None:
            raise ValueError(f'Block {index} needs two WebVTT times with no cue settings.')
        start, end = map(milliseconds, timing.groups())
        if not previous_end <= start < end:
            raise ValueError(f'Block {index} has out-of-order or overlapping times.')
        from_tick, to_tick = first_tick(start), first_tick(end)
        if from_tick == to_tick:
            raise ValueError(f'Block {index} contains no 60 Hz preview tick.')
        caption = '\n'.join(lines)
        if '<' in caption or '&' in caption or '-->' in caption:
            raise ValueError(f'Block {index} contains WebVTT markup. Use plain caption text.')
        cues.append(dict(start_tick=from_tick, end_tick=to_tick, text=caption))
        previous_end = end
    if not cues:
        raise ValueError('The WebVTT file has no caption cues.')
    return cues


def convert(source, output, language):
    cues = read_cues(source)
    packet = dict(version=1, language=language, cues=cues)
    with TemporaryDirectory(dir=output.parent, prefix='.subtitle-import-') as temp:
        stage = Path(temp) / 'captions.json'
        stage.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        SubtitleTrack(stage)
        # Publish the validated file atomically and refuse to replace any existing track.
        os.link(stage, output)
    return len(cues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--language', default='en')
    args = parser.parse_args()
    try:
        count = convert(args.input, args.output, args.language)
    except FileExistsError:
        parser.exit(1, 'Choose a new subtitle track filename. The existing file was preserved.\n')
    except (OSError, ValueError) as error:
        parser.exit(1, f'Could not import subtitles. {error}\n')
    print(f'Imported {count} caption cues.')


if __name__ == '__main__':
    main()
