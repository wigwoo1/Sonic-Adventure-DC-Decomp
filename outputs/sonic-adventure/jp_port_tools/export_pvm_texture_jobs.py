"""Audit or export local PVM inventory entries using native texture identities."""

import argparse
from collections import Counter
from contextlib import ExitStack
import ctypes as C
import hashlib
import json
from pathlib import Path

from hd_texture_catalog import FrameTextures, SURFACE_MASK
from native_pvm_test_support import PVM
from native_packet_test_support import bind
from native_texture_test_support import Info, List, Name, Record, Runtime
from native_video_test_support import Video
from pvr_texture_inventory import inventory_archive
from supir_texture_bridge import ensure_surface_job, sha


class ArchiveExporter:
    def __init__(self, build, jobs, scale, budget):
        manifest = json.loads((build / 'build_verification.json').read_bytes())
        for key in ('frames_DLL', 'GPU_DLL'):
            if sha(Path(manifest[key])) != manifest[key + '_sha256']:
                raise ValueError(f'Unexpected qualified library checksum for {key}')
        self.runtime = Runtime(Path(manifest['frames_DLL']))
        self.pvm = PVM(self.runtime.dll)
        self.load_memory = bind(self.runtime.dll, 'jp_memory_load_list', C.c_int,
                                C.c_void_p, C.c_void_p, C.c_size_t)
        self.video = Video(self.runtime.dll)
        self.reader = FrameTextures(Path(manifest['GPU_DLL']), self.runtime.dll)
        self.jobs, self.scale, self.budget = jobs, scale, budget

    def release(self, listing):
        self.pvm.clear()
        self.runtime.clear()
        self.video.clear()
        if self.pvm.release(C.byref(listing)) != 1:
            raise RuntimeError('Could not release the archive textures')

    def export(self, raw):
        archive = inventory_archive(raw)
        if archive['format'] != 'PVM':
            raise ValueError('The native offline exporter accepts PVM archives')
        entries = archive['textures']
        if not entries:
            return []

        names = (Name * len(entries))()
        filenames = [C.create_string_buffer(28) for _ in entries]
        for record, filename in zip(names, filenames):
            record.filename = C.addressof(filename)
        listing = List(names, len(entries))
        source = C.create_string_buffer(raw)
        pvm = self.pvm
        with ExitStack() as shutdown:
            if self.video.init(64, 64, 0, 1) != 0:
                raise RuntimeError('Could not initialize the native video state')
            shutdown.callback(self.video.shutdown)
            capacity = len(entries) + 1
            if self.runtime.init(capacity, capacity, self.budget) != 0:
                raise RuntimeError(f'Could not initialize the native texture owner ({self.runtime.status()})')
            shutdown.callback(self.runtime.shutdown)
            shutdown.callback(pvm.shutdown)
            shutdown.callback(self.release, listing)
            if pvm.load(C.byref(listing), len(entries), 28, source, len(raw)) != 1:
                raise ValueError(f'Native PVM load failed (memory status {pvm.status()})')
            if self.jobs is not None:
                self.jobs.mkdir(parents=True, exist_ok=True)
            return self.export_loaded(raw, archive, listing)

    def export_loaded(self, raw, archive, listing):
        colors = (C.c_uint32 * 1024)()
        snapshot = self.video.snapshot()
        if self.video.palette(C.byref(snapshot), colors) != 0:
            raise RuntimeError('Could not read the native palette')
        defined = set()
        for palette in archive['palettes']:
            start = palette['bank'] * 16 + palette['first_entry']
            defined.update(range(start, start + palette['entries']))

        results = []
        owners = {}
        for entry in archive['textures']:
            row = {key: entry.get(key) for key in
                   ('texture_number', 'name', 'global_index', 'encoded_sha256')}
            results.append(row)
            pointer = self.runtime.lookup(C.byref(listing), entry['directory_slot'])
            if not pointer:
                row.update(status='unresolved', error='No native surface for the archive entry')
                continue
            record = Record.from_address(pointer)
            tsp, tcw = record.tspparambuffer, record.texparambuffer
            word = tcw & SURFACE_MASK
            previous = owners.setdefault(word, row)
            if previous['encoded_sha256'] != row['encoded_sha256']:
                row.update(shadowed_in_archive=True,
                           native_owner_texture_number=previous['texture_number'],
                           native_owner_identity=previous.get('identity'))
                self.export_shadowed(raw, archive['header_flags'], entry, row, colors, defined)
                continue
            self.export_surface(row, tsp, tcw, entry['indexed_bits'], colors, defined)
        return results

    def export_shadowed(self, raw, flags, entry, row, colors, defined):
        offset = entry['chunk_offset']
        chunk_size = 16 + entry['encoded_bytes']
        source = C.create_string_buffer(raw[offset:offset + chunk_size])
        metadata = Info(texaddr=C.addressof(source))
        names = (Name * 1)()
        listing = List(names, 1)
        # The standalone loader chooses an unused ID. The archive's live
        # aliases remain bound to their original surfaces throughout.
        self.runtime.setname(C.byref(names[0]), C.byref(metadata), 0, 0x40000000)
        try:
            if self.load_memory(C.byref(listing), source, chunk_size) != 1:
                row.update(status='unresolved', error=f'Shadowed payload could not load ({self.pvm.status()})')
                return
            pointer = self.runtime.lookup(C.byref(listing), 0)
            if not pointer:
                row.update(status='unresolved', error='No native surface for the shadowed payload')
                return
            if entry['indexed_bits'] and flags & 0x400 and entry.get('global_index') is not None:
                self.runtime.palette(pointer, (entry['global_index'] >> 26) & 63)
            record = Record.from_address(pointer)
            self.export_surface(row, record.tspparambuffer, record.texparambuffer,
                                entry['indexed_bits'], colors, defined)
        finally:
            self.release(listing)

    def export_surface(self, row, tsp, tcw, bits, colors, defined):
        if bits:
            start = ((tcw >> 21) & 63) * 16 if bits == 4 else ((tcw >> 25) & 3) * 256
            if not defined.issuperset(range(start, start + (1 << bits))):
                row.update(status='unresolved', error='The archive does not define the entire palette bank')
                return
        word = tcw & SURFACE_MASK
        address, length = self.runtime.surface_data(word), self.runtime.surface_bytes(word)
        identity = self.reader.identify_surface(tsp, tcw, address, length, colors)
        if identity is None:
            row.update(status='unresolved', error='The decoder cannot identify the native surface')
            return
        if self.jobs is None:
            row.update(status='identified', identity=identity.sha256)
            return
        try:
            status = ensure_surface_job(self.reader, tsp, tcw, address, length, identity,
                                        self.jobs, self.scale, colors, 0)
            row.update(status=status, identity=identity.sha256)
        except (OSError, ValueError) as error:
            row.update(status='failed', error=str(error))


def export_inventory(root, inventory, exporter):
    result = []
    for entry in inventory['archives']:
        if entry['format'] != 'PVM':
            continue
        path = (root / entry['path']).resolve()
        record = dict(path=entry['path'], expected_entries=len(entry['textures']))
        try:
            if not path.is_relative_to(root):
                raise ValueError('Archive path leaves the inventory root')
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry['sha256']:
                raise ValueError('Archive content differs from its inventory checksum')
            record['entries'] = exporter.export(raw)
        except (OSError, ValueError, RuntimeError) as error:
            record['error'] = str(error)
        result.append(record)
    return dict(version=1, archives=result, skipped_non_pvm=sum(a['format'] != 'PVM' for a in inventory['archives']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'inventory', 'build', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--jobs', type=Path)
    mode.add_argument('--audit-only', action='store_true', help='Identify textures without writing images or jobs')
    parser.add_argument('--scale', type=int, default=2)
    parser.add_argument('--budget-mib', type=int, default=128)
    args = parser.parse_args()
    root, report = args.root.resolve(), args.report.resolve()
    jobs = args.jobs.resolve() if args.jobs is not None else None
    if args.scale < 2 or args.budget_mib < 1:
        parser.error('--scale must be at least 2 and --budget-mib must be positive')
    if (jobs is not None and jobs.is_relative_to(root)) or report.is_relative_to(root):
        parser.error('Keep generated jobs and reports outside the source root')
    if report.exists() or not report.parent.is_dir():
        parser.error('Choose a new report file in an existing output directory')
    inventory = json.loads(args.inventory.read_bytes())
    if inventory.get('version') != 1:
        parser.error('Unsupported texture inventory version')
    exporter = ArchiveExporter(args.build.resolve(), jobs, args.scale, args.budget_mib << 20)
    result = export_inventory(root, inventory, exporter)
    eligible = result['archives']
    rows = [row for archive in eligible for row in archive.get('entries', [])]
    counts = Counter(row['status'] for row in rows)
    failed = [row for row in eligible if 'error' in row]
    result.update(mode='audit' if args.audit_only else 'export', counts=dict(counts), failed_archives=len(failed),
                  inventory_errors=len(inventory['errors']),
                  expected_entries=sum(row['expected_entries'] for row in eligible),
                  entries_in_failed_archives=sum(row['expected_entries'] for row in failed),
                  shadowed_entries=sum(row.get('shadowed_in_archive', False) for row in rows),
                  unique_native_identities=len({row['identity'] for row in rows if 'identity' in row}))
    with report.open('x', encoding='utf-8') as file:
        json.dump(result, file, indent=2, ensure_ascii=False)
        file.write('\n')
    print(json.dumps({key: value for key, value in result.items() if key != 'archives'}))
    if failed or counts['failed'] or counts['unresolved'] or inventory['errors']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
