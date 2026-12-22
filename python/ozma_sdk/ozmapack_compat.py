# SPDX-License-Identifier: MIT
"""Capture immutable, externally staged Snap or Flatpak trees for offline review."""
import argparse
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from .ozmapack import Package
from .ozmapack_backup import backup


def _snap(raw, *, allow_base=False):
    import yaml  # Optional PyYAML dependency for the Snap adapter only.

    class Loader(yaml.BaseLoader):
        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                raise ValueError("aliases are unsupported")
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            result = super().construct_mapping(node, deep)
            if len(result) != len(node.value):
                raise ValueError("duplicate key")
            return result

    doc = yaml.load(raw, Loader=Loader)
    if not isinstance(doc, dict) or doc.get('type', 'app') != ('base' if allow_base else 'app'):
        raise ValueError('expected base snap' if allow_base else 'expected application snap')
    name = doc.get('name')
    if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name) or len(name) > 40 or name.isdigit():
        raise ValueError('invalid snap name')
    if allow_base and doc.get('type') == 'base':
        return name, doc
    apps = doc.get('apps')
    if not isinstance(apps, dict) or not apps or not all(isinstance(v, dict) for v in apps.values()):
        raise ValueError('invalid snap apps')
    return name, doc


def _flatpak(raw):
    cfg = configparser.ConfigParser(interpolation=None, delimiters=('=',),
                                    comment_prefixes=('#',), strict=True)
    cfg.optionxform = str
    cfg.read_string(raw)
    if cfg.defaults() or 'Application' not in cfg or 'Runtime' in cfg:
        raise ValueError('expected Flatpak Application metadata')
    name = cfg['Application'].get('name', '')
    if len(name) > 255 or not re.fullmatch(r'(?:[A-Za-z_][A-Za-z0-9_]*\.){2,}[A-Za-z_][A-Za-z0-9_-]*', name):
        raise ValueError('invalid Flatpak ID')
    return name, {section: dict(cfg[section]) for section in cfg.sections()}


def inspect(pack, expected, ecosystem):
    """Read declarations from the pinned snapshot, never the live source tree."""
    if ecosystem == 'appimage':
        from .ozmapack_appimage import inspect_appimage
        return inspect_appimage(pack, expected)
    if not expected or ecosystem not in ('snap', 'flatpak'):
        raise ValueError('expected generation and ecosystem')
    pack.verify(expected=expected)
    metadata = 'meta/snap.yaml' if ecosystem == 'snap' else 'metadata'
    entry = pack.resolve('entry:' + metadata, at=expected)
    if entry.kind != 'file' or not 0 < entry.size <= 262144:
        raise ValueError('expected bounded regular metadata file')
    data = entry.read(0, entry.size)
    raw = data.decode('utf-8')
    if '\x00' in raw:
        raise ValueError('NUL in metadata')
    name, declarations = (_snap if ecosystem == 'snap' else _flatpak)(raw)
    return dict(schema='org.ozma.compat-inventory/1', ecosystem=ecosystem,
                source_name=name, generation=expected, metadata_sha256=hashlib.sha256(data).hexdigest(),
                declarations=declarations, disposition='inventory-only', grants=[])


def capture(root, destination, ecosystem, *, expected_name=None):
    if ecosystem not in ('snap', 'flatpak'):
        raise ValueError('expected a staged Snap or Flatpak tree')
    root = Path(root).resolve(strict=True)
    dest = Path(destination)
    if dest.resolve().is_relative_to(root):
        raise ValueError('destination inside source')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / 'snapshot'
        backup(root, stage)
        with Package.open(stage) as pack:
            result = inspect(pack, pack.head, ecosystem)
            if expected_name is not None and result['source_name'] != expected_name:
                raise ValueError('application identity mismatch')
        os.link(stage, dest)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ecosystem', choices=['snap', 'flatpak'])
    parser.add_argument('root', type=Path)
    parser.add_argument('destination', type=Path)
    print(json.dumps(capture(**vars(parser.parse_args())), sort_keys=True))
