"""Create a local VMU card and install a program and companion file together."""

import argparse
import ctypes as C
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile

from host_vmu_round_trip import BLOCK_BYTES, CARD_BLOCKS, DRIVE_A1, I, P, U, CardSession, validate_vmu_names
from native_packet_test_support import bind


class BusTime(C.Structure):
    _fields_ = [('year', C.c_uint16)]
    _fields_ += [(name, C.c_uint8) for name in ('month', 'day', 'hour', 'minute', 'second', 'weekday')]


def read_payload(path):
    maximum = BLOCK_BYTES * CARD_BLOCKS
    with path.open('rb') as handle:
        payload = handle.read(maximum + 1)
    if not payload or len(payload) > maximum or len(payload) % BLOCK_BYTES:
        raise ValueError(f'{path.name} must contain whole 512-byte blocks and fit within a VMU image.')
    return payload


def prepare_card(dll, executable, executable_name, companion, companion_name, output):
    validate_vmu_names((executable_name, companion_name))
    if output.exists() or not output.parent.is_dir():
        raise ValueError('Choose a new card directory with an existing parent.')
    guest, data = map(read_payload, (executable, companion))
    session = CardSession(dll)
    format_card = bind(session.lib, 'buFormatDisk', I, I, P, I, C.POINTER(BusTime), U)
    card_error = bind(session.lib, 'buGetLastError', I, I)
    install = bind(session.lib, 'jp_vmu_queue_card_export', I, I, C.c_char_p, P, U,
                   C.c_char_p, P, U, C.POINTER(BusTime))
    load = bind(session.lib, 'buLoadFile', I, I, C.c_char_p, P, U)
    now = datetime.now()
    stamp = BusTime(now.year, now.month, now.day, now.hour, now.minute, now.second, (now.weekday() + 1) % 7)

    with tempfile.TemporaryDirectory(prefix='.vmu-prepare-', dir=output.parent) as temp:
        stage = Path(temp) / 'card'
        stage.mkdir()
        session.mount(stage, create=True)
        try:
            label = C.create_string_buffer(b'NATIVE-VMU'.ljust(32, b'\0'))
            session.checked(format_card(DRIVE_A1, label, 0, C.byref(stamp), 0), 'Queueing A1 format')
            session.wait_for_sdk('A1 format')
            session.checked(card_error(DRIVE_A1), 'Formatting the fresh A1 card')
            guest_buffer, data_buffer = C.create_string_buffer(guest), C.create_string_buffer(data)
            session.checked(install(DRIVE_A1, executable_name.encode('ascii'), guest_buffer,
                                    len(guest) // BLOCK_BYTES, companion_name.encode('ascii'),
                                    data_buffer, len(data) // BLOCK_BYTES, C.byref(stamp)),
                            'Queueing the VMU file pair')
            session.wait_for_sdk('VMU file installation')
            session.checked(card_error(DRIVE_A1), 'Installing the pair on the fresh card')
            for name, payload in ((executable_name, guest), (companion_name, data)):
                destination = C.create_string_buffer(len(payload))
                session.checked(load(DRIVE_A1, name.encode('ascii'), destination, len(payload) // BLOCK_BYTES),
                                f'Queueing the verification read for {name}')
                session.wait_for_sdk('Readback')
                session.checked(card_error(DRIVE_A1), f'Verifying the installed file {name}')
                if destination.raw != payload:
                    raise RuntimeError(f'VMU readback differs from the source of {name}.')
        finally:
            session.close()
        card = stage / 'VMU_A1.VMU'
        report = dict(card=card.name, card_sha256=hashlib.sha256(card.read_bytes()).hexdigest(),
                      files=[dict(vmu_name=name, bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
                             for name, payload in ((executable_name, guest), (companion_name, data))])
        (stage / 'prepare.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        os.rename(stage, output)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('dll', 'program', 'companion', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--program-name', required=True)
    parser.add_argument('--companion-name', required=True)
    args = parser.parse_args()
    try:
        report = prepare_card(args.dll.resolve(), args.program.resolve(), args.program_name,
                              args.companion.resolve(), args.companion_name, args.output.resolve())
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(report, indent=2))
