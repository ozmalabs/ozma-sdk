# SPDX-License-Identifier: MIT
"""Content-addressed, narrowly scoped DOCX media operations."""

import hashlib
import re
from io import BytesIO
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .delta_anchors import Resource

_MAX_ARCHIVE = 32 * 1024 * 1024
_MAX_MEDIA = 16 * 1024 * 1024
_MEDIA_PATH = re.compile(r'word/media/[^/\\\x00]+\Z')


def media_resource(authority, document_id, path):
    """Return a stable logical identity for a media resource."""
    return Resource(authority, document_id, path)


def _archive(data):
    if type(data) is not bytes or len(data) > _MAX_ARCHIVE:
        raise ValueError('invalid or oversized DOCX archive')
    try:
        archive = ZipFile(BytesIO(data))
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(names) > 1024 or len(names) != len({n.casefold() for n in names}):
            raise ValueError('ambiguous DOCX archive')
        if any(entry.flag_bits & 1 for entry in entries):
            raise ValueError('encrypted DOCX archive unsupported')
        if sum(entry.file_size for entry in entries) > _MAX_ARCHIVE:
            raise ValueError('oversized DOCX archive')
        if any(name.lower().startswith('_xmlsignatures/') for name in names):
            raise ValueError('signed DOCX archive unsupported')
        if any(name.endswith('.rels') and b'digital-signature/' in archive.read(name) for name in names):
            raise ValueError('signed DOCX archive unsupported')
        return archive, entries
    except (BadZipFile, OSError, RuntimeError) as exc:
        raise ValueError('invalid DOCX archive') from exc


def media(data):
    """Map DOCX internal word/media paths to SHA-256 hex digests."""
    archive, entries = _archive(data)
    try:
        result = {}
        for entry in entries:
            if _MEDIA_PATH.fullmatch(entry.filename):
                if entry.file_size > _MAX_MEDIA:
                    raise ValueError('oversized media part')
                result[entry.filename] = hashlib.sha256(archive.read(entry)).hexdigest()
        return result
    finally:
        archive.close()


def _image_type(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9'):
        return 'jpeg'
    return None


def replace_media(data, path, expected_digest, replacement):
    """Replace one PNG/JPEG part only when its exact current digest matches."""
    if type(path) is not str or not _MEDIA_PATH.fullmatch(path):
        raise ValueError('invalid media path')
    if type(expected_digest) is not str or not re.fullmatch(r'[0-9a-f]{64}', expected_digest):
        raise ValueError('invalid media digest')
    if type(replacement) is not bytes or len(replacement) > _MAX_MEDIA:
        raise ValueError('invalid or oversized replacement')
    kind = _image_type(replacement)
    if (
        kind is None
        or (kind == 'png' and not path.lower().endswith('.png'))
        or (kind == 'jpeg' and not path.lower().endswith(('.jpg', '.jpeg')))
    ):
        raise ValueError('replacement image type mismatch')
    archive, entries = _archive(data)
    try:
        found = [entry for entry in entries if entry.filename == path]
        if len(found) != 1 or found[0].file_size > _MAX_MEDIA:
            raise ValueError('missing, ambiguous or oversized media part')
        original = archive.read(found[0])
        if (
            _image_type(original) != kind
            or sum(e.file_size for e in entries) - len(original) + len(replacement) > _MAX_ARCHIVE
        ):
            raise ValueError('media type or size mismatch')
        if hashlib.sha256(original).hexdigest() != expected_digest:
            raise ValueError('media digest mismatch')
        out = BytesIO()
        with ZipFile(out, 'w', ZIP_DEFLATED) as target:
            for entry in entries:
                target.writestr(entry, replacement if entry.filename == path else archive.read(entry))
        if out.tell() > _MAX_ARCHIVE:
            raise ValueError('oversized output')
        return out.getvalue()
    finally:
        archive.close()
