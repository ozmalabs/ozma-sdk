# SPDX-License-Identifier: MIT
"""Reference semantics for org.ozma.terminal-graph/1.

Pure functions over the published records: graph integrity, size policy,
attachment indication, style resolution, program-sequence filtering, transport
substitution and native configuration import for replacement. This is a
conformance model, not a terminal emulator or multiplexer.
"""
import json
import re
import tomllib
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/terminal/graph-v1.schema.json'
PRECEDENCE = {'organisation': 0, 'user': 1, 'program': 2}
MIN_CONTRAST = 4.5


class Unsupported(ValueError):
    """A native construct the replacement cannot honour. Never dropped."""


def verify(graph):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(graph)
    ids = {}
    for group in ('endpoints', 'sessions', 'transports', 'presentations', 'styles', 'clipboards'):
        for record in graph.get(group, []):
            if record['id'] in ids:
                raise ValueError(f'duplicate id {record["id"]}')
            ids[record['id']] = group
    for session in graph['sessions']:
        for window in session['windows']:
            for pane in window['panes']:
                if ids.get(pane['endpoint']) != 'endpoints':
                    raise ValueError(f'pane {pane["id"]} names no endpoint')
            if 'layout' in window and tmux_layout_panes(window['layout']['value']) != len(window['panes']):
                raise ValueError(f'window {window["id"]} layout and panes disagree')
        if 'sizeOwner' in session and ids.get(session['sizeOwner']) != 'presentations':
            raise ValueError('size owner is not a presentation')
        for link in session.get('clipboard', {}).get('links', []):
            if ids.get(link['clipboard']) != 'clipboards':
                raise ValueError(f'session {session["id"]} links no clipboard')
    for view in graph['presentations']:
        if 'clipboard' in view and ids.get(view['clipboard']) != 'clipboards':
            raise ValueError(f'presentation {view["id"]} names no clipboard')
    for record in graph['transports'] + graph['presentations']:
        if ids.get(record['session']) != 'sessions':
            raise ValueError(f'{record["id"]} names no session')
    return graph


def tmux_checksum(body):
    csum = 0
    for ch in body.encode('ascii'):
        csum = ((csum >> 1) + ((csum & 1) << 15) + ch) & 0xffff
    return f'{csum:04x}'


def tmux_layout_panes(layout):
    """Validate a tmux window_layout string and return its pane count."""
    checksum, sep, body = layout.partition(',')
    if not sep or tmux_checksum(body) != checksum:
        raise ValueError('tmux layout checksum mismatch')
    pos, cell = 0, re.compile(r'\d+x\d+,\d+,\d+')

    def node():
        nonlocal pos
        match = cell.match(body, pos)
        if not match:
            raise ValueError('malformed tmux layout')
        pos = match.end()
        if pos < len(body) and body[pos] in '{[':
            close = '}' if body[pos] == '{' else ']'
            pos += 1
            count = node()
            while body[pos] == ',':
                pos += 1
                count += node()
            if body[pos] != close:
                raise ValueError('malformed tmux layout')
            pos += 1
            return count
        leaf = re.compile(r',\d+').match(body, pos)
        if not leaf:
            raise ValueError('malformed tmux layout')
        pos = leaf.end()
        return 1

    count = node()
    if pos != len(body):
        raise ValueError('trailing tmux layout data')
    return count


def by_id(graph, group):
    return {record['id']: record for record in graph[group]}


def attached(graph, session_id):
    return [p for p in graph['presentations'] if p['session'] == session_id]


def resolve_size(graph, session_id):
    session = by_id(graph, 'sessions')[session_id]
    views = attached(graph, session_id)
    if session['sizePolicy'] == 'fixed':
        return dict(session['fixedSize'])
    if not views:
        return None
    if session['sizePolicy'] == 'smallest':
        return {k: min(v['size'][k] for v in views) for k in ('cols', 'rows')}
    return dict(max(views, key=lambda v: v.get('lastActive', 0))['size'])


def request_resize(graph, presentation_id, size):
    """Admit a resize only from an input-capable presentation allowed by policy."""
    view = by_id(graph, 'presentations')[presentation_id]
    session = by_id(graph, 'sessions')[view['session']]
    if view['access'] != 'input':
        return {'status': 'denied', 'reason': 'observe-only'}
    if session['sizePolicy'] == 'fixed':
        if session['sizeOwner'] != presentation_id:
            return {'status': 'denied', 'reason': 'not-size-owner'}
        session['fixedSize'] = dict(size)
    else:
        view['size'] = dict(size)
    return {'status': 'admitted', 'size': resolve_size(graph, session['id'])}


def indication(graph, session_id, may_inspect):
    """What one presentation may learn about every presentation attached."""
    views = attached(graph, session_id)
    summary = {'count': len(views), 'inputCapable': any(v['access'] == 'input' for v in views)}
    if may_inspect:
        summary['presentations'] = [
            {k: v[k] for k in ('id', 'renderer', 'representation', 'access')} for v in views]
        owner = by_id(graph, 'sessions')[session_id].get('sizeOwner')
        if owner:
            summary['sizeOwner'] = owner
    return summary


def luminance(colour):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(int(colour[i:i + 2], 16)) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def styles_for(graph, endpoint):
    return [s for s in graph['styles']
            if all(endpoint['attributes'].get(k) == v for k, v in s['select'].items())]


def resolve_style(graph, presentation_id, endpoint_id, program=()):
    """Resolve intents for one presentation of one endpoint.

    `program` holds intents the remote program requested (for example via
    OSC 11). Returns applied values, degradations and any refusal.
    """
    view = by_id(graph, 'presentations')[presentation_id]
    endpoint = by_id(graph, 'endpoints')[endpoint_id]
    caps = view['capabilities']
    candidates = [(PRECEDENCE[s['source']], i) for s in styles_for(graph, endpoint) for i in s['intents']]
    candidates += [(PRECEDENCE['program'], i) for i in program]
    winners = {}
    for rank, intent in sorted(candidates, key=lambda c: c[0]):
        winners.setdefault(intent['property'], intent)
    applied, degraded, overridden = {}, [], []
    for rank, intent in candidates:
        if winners[intent['property']] is not intent:
            overridden.append(intent['property'])

    def supports(prop, value):
        if prop not in caps['properties']:
            return False
        if prop in ('background', 'foreground') and caps['colour'] == 'none':
            return False
        return prop != 'font' or value in caps['fonts']

    for prop, intent in winners.items():
        chain = [intent['value'], *intent.get('fallback', [])]
        value = next((v for v in chain if supports(prop, v)), None)
        if value is not None:
            applied[prop] = value
            if value != intent['value']:
                degraded.append(prop)
            continue
        if intent['strength'] == 'preferred':
            degraded.append(prop)
            continue
        alternative = next((a for a in intent.get('alternatives', []) if supports(a['property'], a['value'])), None)
        if alternative is None:
            return {'status': 'refused', 'reason': f'required {prop} cannot be presented'}
        applied[alternative['property']] = alternative['value']
        degraded.append(prop)
    if 'background' in applied:
        fg = applied.get('foreground')
        if fg is None or contrast(fg, applied['background']) < MIN_CONTRAST:
            if fg is not None and winners['foreground']['strength'] == 'required':
                return {'status': 'refused', 'reason': 'required colours are unreadable'}
            applied['foreground'] = max(('#000000', '#ffffff'), key=lambda c: contrast(c, applied['background']))
            if fg is not None:
                degraded.append('foreground')
    return {'status': 'degraded' if degraded else 'applied', 'applied': applied,
            'degraded': sorted(set(degraded)), 'overridden': sorted(set(overridden))}


OSC = re.compile(rb'\x1b\](\d+);(.*?)(?:\x07|\x1b\\)', re.S)
OSC_PROPERTY = {b'10': 'foreground', b'11': 'background'}


def filter_program_output(data, permissions=()):
    """Split program output into bytes to render and requested intents.

    Colour changes become `program` intents for style resolution. Clipboard
    writes (OSC 52) and titles (OSC 0/2) pass only with explicit permission.
    """
    requests, out, pos = [], bytearray(), 0
    for match in OSC.finditer(data):
        out += data[pos:match.start()]
        pos = match.end()
        code, value = match.group(1), match.group(2)
        if code in OSC_PROPERTY and re.fullmatch(rb'#[0-9a-f]{6}', value):
            requests.append({'property': OSC_PROPERTY[code], 'value': value.decode(), 'strength': 'preferred'})
        elif code == b'52':
            # Never rendered: routed to the session's clipboard instead, and
            # only with permission. Queries ("?") need clipboard-read.
            selection, _, payload = value.partition(b';')
            wanted = 'clipboard-read' if payload == b'?' else 'clipboard-write'
            if wanted in permissions:
                requests.append({'clipboard': 'read' if payload == b'?' else 'write',
                                 'selection': selection.decode(), 'data': payload.decode()})
        elif code in (b'0', b'2') and 'title' in permissions:
            out += match.group(0)
    out += data[pos:]
    return bytes(out), requests


def active_presentation(graph, session_id):
    """The input-capable presentation the session is being used from."""
    views = [v for v in attached(graph, session_id) if v['access'] == 'input']
    return max(views, key=lambda v: v.get('lastActive', 0), default=None)


def clipboard_targets(graph, session_id, direction):
    """Clipboard ids a session copies to (`write`) or pastes from (`read`).

    Default `follow-active`: the clipboard of the presentation currently in
    use, so a copy lands where the user is. Explicit links may point anywhere
    in the graph. An empty result means the request is refused, not dropped.
    """
    session = by_id(graph, 'sessions')[session_id]
    policy = session.get('clipboard', {'mode': 'follow-active'})
    if policy['mode'] == 'linked':
        return [l['clipboard'] for l in policy['links'] if l['direction'] in (direction, 'both')]
    view = active_presentation(graph, session_id)
    return [view['clipboard']] if view and 'clipboard' in view else []


def route_clipboard(graph, session_id, request):
    targets = clipboard_targets(graph, session_id, request['clipboard'])
    if not targets:
        return {'status': 'refused', 'reason': 'no clipboard for this session'}
    return {'status': 'routed', 'targets': targets}


def substitution(old, new):
    """Observable differences when one transport replaces another."""
    changes = []
    for key in ('kind', 'roaming', 'localEcho', 'scrollback'):
        if old[key] != new[key]:
            changes.append({'property': key, 'from': old[key], 'to': new[key]})
    return changes


TMUX_OPTIONS = {
    'history-limit': ('scrollbackLines', int),
    'window-size': ('sizePolicy', {'smallest': 'smallest', 'latest': 'latest', 'manual': 'fixed'}.__getitem__),
    'default-terminal': ('term', str),
}


def tmux_replacement(conf):
    """Map a tmux.conf onto Ozma persistence settings, or refuse.

    Same-dialect export keeps every byte; this is the separate question of
    whether Ozma can take over the configuration. Any directive without a
    declared mapping is reported, never ignored.
    """
    settings, unsupported = {}, []
    for number, line in enumerate(conf.decode('utf-8').splitlines(), 1):
        words = line.split('#', 1)[0].split()
        if not words:
            continue
        if words[0] in ('set', 'set-option') and len(words) >= 3:
            flags = [w for w in words[1:] if w.startswith('-')]
            name, *value = [w for w in words[1:] if not w.startswith('-')]
            if set(flags) <= {'-g'} and name in TMUX_OPTIONS and len(value) == 1:
                key, convert = TMUX_OPTIONS[name]
                try:
                    settings[key] = convert(value[0].strip('"\''))
                    continue
                except (KeyError, ValueError):
                    pass
        unsupported.append(f'line {number}: {line.strip()}')
    if unsupported:
        raise Unsupported('; '.join(unsupported))
    return settings


ALACRITTY = {('colors', 'primary', 'background'): 'background',
             ('colors', 'primary', 'foreground'): 'foreground',
             ('font', 'normal', 'family'): 'font'}


def alacritty_replacement(conf):
    """Map alacritty TOML onto user style intents, or refuse."""
    intents, unsupported = [], []

    def walk(table, path):
        for key, value in table.items():
            here = (*path, key)
            if isinstance(value, dict):
                walk(value, here)
            elif here in ALACRITTY:
                intents.append({'property': ALACRITTY[here], 'value': str(value).lower()
                                if ALACRITTY[here] != 'font' else value, 'strength': 'preferred'})
            else:
                unsupported.append('.'.join(here))
    walk(tomllib.loads(conf.decode('utf-8')), ())
    if unsupported:
        raise Unsupported(', '.join(unsupported))
    return intents


SSH_KEYS = {'hostname', 'user', 'port', 'proxyjump'}


def ssh_replacement(conf):
    """Map ssh_config Host blocks onto transport targets, or refuse."""
    hosts, current, unsupported = {}, None, []
    for number, line in enumerate(conf.decode('utf-8').splitlines(), 1):
        text = line.split('#', 1)[0].strip()
        if not text:
            continue
        key, _, value = text.replace('=', ' ', 1).partition(' ')
        key, value = key.lower(), value.strip()
        if key == 'host' and len(value.split()) == 1 and not set(value) & set('*?!'):
            current = hosts.setdefault(value, {})
        elif key in SSH_KEYS and current is not None:
            current[key] = value
        else:
            unsupported.append(f'line {number}: {line.strip()}')
    if unsupported:
        raise Unsupported('; '.join(unsupported))
    return hosts


REPLACEMENTS = {'tmux-conf/3': tmux_replacement, 'alacritty-toml/0.13': alacritty_replacement,
                'ssh-config/1': ssh_replacement}


def native_observation(dialect, data):
    """Observable Ozma settings for a native config, or Unsupported."""
    result = REPLACEMENTS[dialect](data)
    if dialect == 'alacritty-toml/0.13':
        return {i['property']: i['value'] for i in result}
    return result
