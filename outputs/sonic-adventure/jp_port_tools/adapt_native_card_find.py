"""Guard failed VMU filename enumeration in a privately extracted source body."""

import hashlib


ORIGINAL_SHA256 = '4e05c572291ab71bb02279b95605f71041865ef5c58b2d7fc6adecbb668fd798'


def adapt(body):
    if hashlib.sha256(body).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('The card lookup body differs from the reviewed Japanese revision.')
    for call in (b'found = buFindFirstFile(drive, file);', b'found = buFindNextFile(drive, file);'):
        if body.count(call) != 1:
            raise ValueError('The expected enumeration call is missing or repeated.')
        body = body.replace(call, call + b'\n    if (found < 0) return -1;')
    return body
