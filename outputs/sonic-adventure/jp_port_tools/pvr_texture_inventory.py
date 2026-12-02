"""Inventory bounded PVM, PVR and palette archives without decoding pixels."""

import argparse
from collections import defaultdict
import hashlib
import json
import mmap
from pathlib import Path
import struct


CHUNK_HEADER = struct.Struct('<4sI')
TEXTURE_HEADER = struct.Struct('<IHH')
PALETTE_HEADER = struct.Struct('<Hhhh')
PVM_HEADER = struct.Struct('<Hh')
ARCHIVE_TAGS = {b'PVMH', b'PVRT', b'GBIX', b'PVPL'}
ARCHIVE_SUFFIXES = {'.pvm', '.pvr', '.pvp'}
MIP_LAYOUTS = {2, 4, 6, 8, 17}
KNOWN_LAYOUTS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 16, 17}


def checksum(data, begin, end):
    checksum = hashlib.sha256()
    for offset in range(begin, end, 1 << 20):
        checksum.update(data[offset:min(offset + (1 << 20), end)])
    return checksum.hexdigest()


def zero_padding(data, offset):
    return all(not any(data[pos:pos + (1 << 20)]) for pos in range(offset, len(data), 1 << 20))


def read_chunk(data, offset):
    if len(data) - offset < CHUNK_HEADER.size:
        raise ValueError(f'Truncated chunk header at byte {offset}')
    tag, size = CHUNK_HEADER.unpack_from(data, offset)
    begin = offset + CHUNK_HEADER.size
    end = begin + size
    if end > len(data):
        raise ValueError(f'Chunk at byte {offset} exceeds the file')
    return tag, begin, end


def pvm_table(data, begin, end):
    if end - begin < PVM_HEADER.size:
        raise ValueError('Truncated PVM directory header')
    flags, count = PVM_HEADER.unpack_from(data, begin)
    stride = 2 + sum(width for bit, width in ((1, 28), (2, 2), (4, 2), (8, 4)) if flags & bit)
    start = begin + PVM_HEADER.size
    if count < 0 or count * stride > end - start:
        raise ValueError('PVM directory entries exceed the header')
    entries = {}
    for slot in range(count):
        offset = start + slot * stride
        number = struct.unpack_from('<H', data, offset)[0]
        if number >= count or number in entries:
            raise ValueError(f'Invalid or duplicate PVM texture number {number}')
        entry = dict(directory_slot=slot, texture_number=number)
        cursor = offset + 2
        if flags & 1:
            entry['name'] = data[cursor:cursor + 28].split(b'\0', 1)[0].decode('cp932', errors='replace')
            cursor += 28
        for bit, label in ((2, 'category_code'), (4, 'entry_info')):
            if flags & bit:
                entry[label] = struct.unpack_from('<H', data, cursor)[0]
                cursor += 2
        if flags & 8:
            entry['global_index'] = struct.unpack_from('<I', data, cursor)[0]
        entries[number] = entry
    return flags, entries


def texture_metadata(data, begin, end, offset):
    if end - begin <= TEXTURE_HEADER.size:
        raise ValueError(f'Truncated PVRT payload at byte {offset}')
    texture_type, width, height = TEXTURE_HEADER.unpack_from(data, begin)
    if not width or not height:
        raise ValueError(f'Zero texture dimension at byte {offset}')
    layout = (texture_type >> 8) & 255
    indexed_bits = {5: 4, 6: 4, 7: 8, 8: 8}.get(layout)
    compression = {3: 'vq', 4: 'vq', 16: 'small-vq', 17: 'small-vq'}.get(layout)
    return dict(chunk_offset=offset, texture_type=texture_type, pixel_format=texture_type & 255,
                storage_layout=layout, width=width, height=height, indexed_bits=indexed_bits, compression=compression,
                mipmapped=layout in MIP_LAYOUTS if layout in KNOWN_LAYOUTS else None,
                encoded_bytes=end - begin - TEXTURE_HEADER.size,
                encoded_sha256=checksum(data, begin, end))


def palette_metadata(data, begin, end, offset):
    if end - begin < PALETTE_HEADER.size:
        raise ValueError(f'Truncated PVPL header at byte {offset}')
    mode, bank, first, count = PALETTE_HEADER.unpack_from(data, begin)
    sample_bytes = {0: 2, 1: 2, 2: 2, 6: 4}.get(mode)
    if min(bank, first, count) < 0 or (sample_bytes and count * sample_bytes > end - begin - PALETTE_HEADER.size):
        raise ValueError(f'Invalid PVPL color span at byte {offset}')
    return dict(chunk_offset=offset, mode=mode, bank=bank, first_entry=first, entries=count,
                encoded_sha256=checksum(data, begin, end))


def inventory_archive(data):
    first_tag, begin, end = read_chunk(data, 0)
    if first_tag not in ARCHIVE_TAGS:
        raise ValueError('File does not begin with a supported texture archive tag')
    table = None
    offset = 0
    info = dict(format='PVR', textures=[], palettes=[], other_chunks=[])
    if first_tag == b'PVMH':
        flags, table = pvm_table(data, begin, end)
        info.update(format='PVM', header_flags=flags, declared_textures=len(table))
        offset = end
    elif first_tag == b'PVPL':
        info['format'] = 'palette'

    global_index = None
    while offset < len(data):
        if not data[offset:offset + 4].strip(b'\0') and zero_padding(data, offset):
            info['trailing_padding_bytes'] = len(data) - offset
            break
        tag, begin, end = read_chunk(data, offset)
        if tag == b'PVRT':
            row = texture_metadata(data, begin, end, offset)
            number = len(info['textures'])
            if table is not None:
                if number not in table:
                    raise ValueError('More PVRT chunks than declared in the PVM directory')
                row.update(table[number])
            else:
                row['texture_number'] = number
            if global_index is not None:
                row['gbix_global_index'] = global_index
                global_index = None
            if row['indexed_bits']:
                row['preceding_palette_chunks'] = len(info['palettes'])
            info['textures'].append(row)
        elif tag == b'PVPL':
            info['palettes'].append(palette_metadata(data, begin, end, offset))
        elif tag == b'GBIX':
            if end - begin < 4 or global_index is not None:
                raise ValueError(f'Invalid GBIX chunk at byte {offset}')
            global_index = struct.unpack_from('<I', data, begin)[0]
        else:
            info['other_chunks'].append(dict(tag=tag.decode('ascii', errors='backslashreplace'),
                                             offset=offset, bytes=end - begin))
        offset = end
    if table is not None and len(info['textures']) != len(table):
        raise ValueError('Fewer PVRT chunks than declared in the PVM directory')
    if global_index is not None or (table is None and not (info['textures'] or info['palettes'])):
        raise ValueError('Standalone texture archive has no complete image or palette')
    return info


def scan(root):
    archives = []
    errors = []
    by_encoding = defaultdict(list)
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        name = path.relative_to(root).as_posix()
        try:
            with path.open('rb') as file:
                magic = file.read(4)
                if magic not in ARCHIVE_TAGS and path.suffix.lower() not in ARCHIVE_SUFFIXES:
                    continue
                if len(magic) < 4:
                    raise ValueError('Truncated texture archive')
                with mmap.mmap(file.fileno(), length=0, access=mmap.ACCESS_READ) as data:
                    archive = inventory_archive(data)
                    archive.update(path=name, bytes=len(data), sha256=checksum(data, 0, len(data)))
        except (OSError, ValueError) as error:
            errors.append(dict(path=name, error=str(error)))
            continue
        archives.append(archive)
        for row in archive['textures']:
            by_encoding[row['encoded_sha256']].append(dict(path=name, texture_number=row['texture_number']))
    duplicates = [dict(encoded_sha256=digest, entries=entries)
                  for digest, entries in sorted(by_encoding.items()) if len(entries) > 1]
    return dict(version=1, archives=archives, errors=errors, duplicate_encodings=duplicates,
                counts=dict(archives=len(archives), errors=len(errors),
                            texture_entries=sum(len(a['textures']) for a in archives),
                            palette_chunks=sum(len(a['palettes']) for a in archives),
                            unique_encodings=len(by_encoding)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error('--root must be an existing folder of local inputs')
    report = scan(args.root.resolve())
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(report, file, indent=2, ensure_ascii=False)
        file.write('\n')
    print(json.dumps(report['counts']))
    if report['errors']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
