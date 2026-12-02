"""Resolve the qualified Windows preview build or a private relocated bundle."""

import hashlib
import json
from pathlib import Path


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_manifest(path):
    manifest = json.loads(path.read_bytes())
    if not isinstance(manifest, dict):
        raise ValueError(f'Invalid preview build manifest {path}')
    return manifest


def preview_libraries(directory):
    manifest = read_manifest(directory / 'build_verification.json')
    if 'window_waitable_base_sha256' not in manifest:
        raise ValueError('Choose a renderer build with DXGI waitable-window support.')
    if 'private_preview_bundle_version' not in manifest:
        return Path(manifest['DLL']), Path(manifest['frames_DLL']), None
    if manifest['private_preview_bundle_version'] != 1 or manifest.get('private_only') is not True:
        raise ValueError('Unknown private preview bundle format.')
    files = manifest.get('files')
    if not isinstance(files, dict) or not {'renderer', 'frames', 'settings'} <= files.keys():
        raise ValueError('The private preview bundle is missing a required library.')
    paths = {}
    for role, entry in files.items():
        name = entry.get('name') if isinstance(entry, dict) else None
        if not isinstance(name, str) or Path(name).name != name or not name.lower().endswith('.dll'):
            raise ValueError(f'Invalid library path in private preview bundle for {role}.')
        path = (directory / name).resolve()
        if not path.is_relative_to(directory.resolve()) or sha256(path) != entry.get('sha256'):
            raise ValueError(f'Private preview bundle library failed verification for {role}.')
        paths[role] = path
    return paths['renderer'], paths['frames'], paths['settings']
