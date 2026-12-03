"""Add bounded native file loading to the reviewed Japanese save reader."""

import hashlib


ORIGINAL_SHA256 = 'ef1c70d64427a6457c5ca949f8c57c9cf5d494690b9498ccec979cf3c690ef32'


def adapt(body):
    if hashlib.sha256(body).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('The save reader differs from the reviewed Japanese revision.')
    before = b'    buLoadFile(save_drive, name, from, blocks);'
    after = b'''    if (blocks <= 0 || (Uint32)blocks > sizeof(card_buffer) / 512 ||
        (Uint32)blocks * 512 < FILE_HEADER(2) + sizeof(saves)) {
        return -2;
    }
    if (buLoadFile(save_drive, name, from, blocks) != 0) {
        return -1;
    }'''
    if body.count(before) != 1:
        raise ValueError('Expected exactly one file load.')
    body = body.replace(before, after)
    before = b'    from += FILE_HEADER(2);'
    after = b'''    if (buGetLastError(save_drive) != 0) {
        return -1;
    }
    from += FILE_HEADER(2);'''
    if body.count(before) != 1:
        raise ValueError('Expected exactly one save payload offset.')
    return body.replace(before, after)
