"""Preserve original boot ordering behind a checked native character switch."""

import hashlib


ORIGINAL_SHA256 = '51967ecdcf32063ded4d70c330231de002f89e2a2f3ad18679f008bc4dead585'


def adapt(body):
    if hashlib.sha256(body).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('The boot initializer differs from the reviewed Japanese revision.')
    body = body.replace(b'void boot_new_game(void)',
                        b'__declspec(dllexport) int jp_boot_new_game_checked(void)')
    call = b'    set_character(CHARACTER_SONIC);'
    if body.count(call) != 1:
        raise ValueError('Expected exactly one initial character switch.')
    body = body.replace(call,
                        b'    int native_status = jp_character_switch(CHARACTER_SONIC);\n'
                        b'    if (native_status != 0) return native_status;')
    body = body.rstrip()
    if not body.endswith(b'}'):
        raise ValueError('Missing initializer closing brace.')
    return body[:-1] + b'    return 0;\n}\n'
