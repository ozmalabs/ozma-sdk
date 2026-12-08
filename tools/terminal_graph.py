# SPDX-License-Identifier: MIT
"""Reference semantics for org.ozma.terminal-graph/1.

Pure functions over the published records: graph integrity, size policy,
attachment indication, style resolution, program-sequence filtering, transport
substitution and native configuration import for replacement. This is a
conformance model, not a terminal emulator or multiplexer.
"""
import base64
import binascii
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
    for group in ('endpoints', 'sessions', 'transports', 'presentations', 'styles', 'clipboards', 'credentials'):
        for record in graph.get(group, []):
            if record['id'] in ids:
                raise ValueError(f'duplicate id {record["id"]}')
            ids[record['id']] = group
    for session in graph['sessions']:
        windows = [window['id'] for window in session['windows']]
        panes = [pane['id'] for window in session['windows'] for pane in window['panes']]
        if len(set(windows)) != len(windows) or len(set(panes)) != len(panes):
            raise ValueError(f'session {session["id"]} repeats a window or pane id')
        for window in session['windows']:
            for pane in window['panes']:
                if ids.get(pane['endpoint']) != 'endpoints':
                    raise ValueError(f'pane {pane["id"]} names no endpoint')
            if 'layout' in window and len(tmux_layout_leaves(window['layout']['value'])) != len(window['panes']):
                raise ValueError(f'window {window["id"]} layout and panes disagree')
        if 'sizeOwner' in session and session['sizeOwner'] not in {v['id'] for v in inputs(graph, session['id'])}:
            raise ValueError('size owner is not an input presentation of this session')
        links = session.get('clipboard', {}).get('links', [])
        for link in links:
            if ids.get(link['clipboard']) != 'clipboards':
                raise ValueError(f'session {session["id"]} links no clipboard')
        if len({link['clipboard'] for link in links}) != len(links):
            raise ValueError(f'session {session["id"]} links one clipboard twice')
        if sum(link['direction'] in ('read', 'both') for link in links) > 1:
            raise ValueError(f'session {session["id"]} has more than one paste source')
        order = [v['lastActive'] for v in attached(graph, session['id']) if v['access'] == 'input']
        if len(set(order)) != len(order):
            raise ValueError(f'session {session["id"]} has tied lastActive values')
    for view in graph['presentations']:
        if 'clipboard' in view and ids.get(view['clipboard']) != 'clipboards':
            raise ValueError(f'presentation {view["id"]} names no clipboard')
    for record in graph['transports'] + graph['presentations']:
        if ids.get(record['session']) != 'sessions':
            raise ValueError(f'{record["id"]} names no session')
    credentials = by_id(graph, 'credentials')
    for credential in credentials.values():
        kind, source, release = credential['kind'], credential['source'], credential['release']
        if kind == 'ozma-session' and source['type'] != 'ozma':
            raise ValueError(f'{credential["id"]}: Ozma sessions are issued by Ozma')
        if (kind == 'ssh-host-trust') != (release == 'public'):
            raise ValueError(f'{credential["id"]}: only host trust is public material')
        if kind == 'password' and release != 'secret':
            raise ValueError(f'{credential["id"]}: a password cannot be used sign-only')
        if source['type'] == 'agent' and ids.get(source['location']) not in ('presentations', 'endpoints'):
            raise ValueError(f'{credential["id"]}: agent location is not in the graph')
    for transport in graph['transports']:
        auth = transport.get('auth')
        if not auth:
            continue
        for ref in auth['credentials']:
            if ids.get(ref) != 'credentials' or credentials[ref]['kind'] == 'ssh-host-trust':
                raise ValueError(f'{transport["id"]}: {ref} is not a client credential')
        if 'hostTrust' in auth and credentials.get(auth['hostTrust'], {}).get('kind') != 'ssh-host-trust':
            raise ValueError(f'{transport["id"]}: hostTrust is not host trust')
    return graph


def tmux_checksum(body):
    csum = 0
    for ch in body.encode('ascii'):
        csum = ((csum >> 1) + ((csum & 1) << 15) + ch) & 0xffff
    return f'{csum:04x}'


def tmux_layout_leaves(layout):
    """Validate a tmux window_layout string and return its pane ids in layout order."""
    checksum, sep, body = layout.partition(',')
    if not sep or tmux_checksum(body) != checksum:
        raise ValueError('tmux layout checksum mismatch')
    pos, cell, leaves = 0, re.compile(r'\d+x\d+,\d+,\d+'), []

    def peek():
        if pos >= len(body):
            raise ValueError('truncated tmux layout')
        return body[pos]

    def node(depth=0):
        nonlocal pos
        if depth >= 128:
            raise ValueError('tmux layout nesting exceeds supported depth')
        match = cell.match(body, pos)
        if not match:
            raise ValueError('malformed tmux layout')
        pos = match.end()
        if pos < len(body) and body[pos] in '{[':
            close = '}' if body[pos] == '{' else ']'
            pos += 1
            node(depth + 1)
            while peek() == ',':
                pos += 1
                node(depth + 1)
            if peek() != close:
                raise ValueError('malformed tmux layout')
            pos += 1
            return
        leaf = re.compile(r',(\d+)').match(body, pos)
        if not leaf:
            raise ValueError('malformed tmux layout')
        pos = leaf.end()
        leaves.append(int(leaf.group(1)))

    node()
    if pos != len(body):
        raise ValueError('trailing tmux layout data')
    if len(set(leaves)) != len(leaves):
        raise ValueError('duplicate tmux pane id in layout')
    return leaves


def tmux_layout_panes(layout):
    return len(tmux_layout_leaves(layout))


def by_id(graph, group):
    return {record['id']: record for record in graph.get(group, [])}


def attached(graph, session_id):
    return [p for p in graph['presentations'] if p['session'] == session_id]


def inputs(graph, session_id):
    return [p for p in attached(graph, session_id) if p['access'] == 'input']


def resolve_size(graph, session_id):
    """The pty size. Only input-capable presentations take part."""
    session = by_id(graph, 'sessions')[session_id]
    views = inputs(graph, session_id)
    if session['sizePolicy'] == 'fixed':
        return dict(session['fixedSize'])
    if not views:
        return None
    if session['sizePolicy'] == 'smallest':
        return {k: min(v['size'][k] for v in views) for k in ('cols', 'rows')}
    return dict(max(views, key=lambda v: v['lastActive'])['size'])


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


def rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def luminance(colour):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# Nominal xterm palettes. Indexed colours 0-15 are user-configurable in most
# renderers, so `16` depth is nominal; 256-colour mode uses only 16-255.
XTERM_16 = ['#000000', '#cd0000', '#00cd00', '#cdcd00', '#0000ee', '#cd00cd', '#00cdcd', '#e5e5e5',
            '#7f7f7f', '#ff0000', '#00ff00', '#ffff00', '#5c5cff', '#ff00ff', '#00ffff', '#ffffff']
CUBE = (0, 95, 135, 175, 215, 255)
XTERM_256 = ([f'#{r:02x}{g:02x}{b:02x}' for r in CUBE for g in CUBE for b in CUBE]
             + [f'#{v:02x}{v:02x}{v:02x}' for v in range(8, 239, 10)])


def quantise(colour, depth):
    """The colour a presentation of `depth` actually shows for `colour`."""
    if depth == 'truecolor':
        return colour
    palette = XTERM_16 if depth == '16' else XTERM_256
    target = rgb(colour)
    return min(palette, key=lambda c: sum((a - b) ** 2 for a, b in zip(rgb(c), target)))


def styles_for(graph, endpoint):
    return [s for s in graph['styles']
            if all(endpoint['attributes'].get(k) == v for k, v in s['select'].items())]


def style_conflicts(graph):
    """Properties two styles of one source both set for the same endpoint."""
    conflicts = []
    for endpoint in graph['endpoints']:
        seen = {}
        for style in styles_for(graph, endpoint):
            for intent in style['intents']:
                key = (style['source'], intent['property'])
                if key in seen:
                    conflicts.append((endpoint['id'], *key))
                seen[key] = style['id']
    return conflicts


PROGRAM_PROPERTIES = ('foreground', 'background')


def program_intents(program):
    """Collapse program requests in order into `preferred` colour intents.

    A program may only request foreground and background colours, may never
    require them and may not name alternatives. A reset withdraws its own
    earlier request; it cannot remove a user or organisation intent.
    """
    current, refused = {}, []
    for request in program:
        if 'query' in request:
            continue
        prop = request.get('property')
        if prop not in PROGRAM_PROPERTIES:
            refused.append(prop)
        elif request.get('reset'):
            current.pop(prop, None)
        elif isinstance(request.get('value'), str) and re.fullmatch(r'#[0-9a-f]{6}', request['value']):
            current[prop] = {'property': prop, 'value': request['value'], 'strength': 'preferred'}
        else:
            refused.append(prop)
    return list(current.values()), refused


def resolve_style(graph, presentation_id, endpoint_id, program=()):
    """Resolve intents for one presentation of one endpoint.

    `program` holds requests from the remote program (OSC 10/11/110/111 via
    `ProgramFilter`). Returns applied values, degradations and any refusal.
    """
    view = by_id(graph, 'presentations')[presentation_id]
    endpoint = by_id(graph, 'endpoints')[endpoint_id]
    caps = view['capabilities']
    if any(c[0] == endpoint_id for c in style_conflicts(graph)):
        return {'status': 'refused', 'reason': 'conflicting styles of one source'}
    requested, refused_program = program_intents(program)
    candidates = [(PRECEDENCE[s['source']], i) for s in styles_for(graph, endpoint) for i in s['intents']]
    candidates += [(PRECEDENCE['program'], i) for i in requested]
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
        if prop in COLOUR_PROPERTIES and caps['colour'] == 'none':
            return False
        return prop != 'font' or value in caps['fonts']

    def show(prop, value):
        if prop in COLOUR_PROPERTIES:
            shown = quantise(value, caps['colour'])
            if shown != value:
                degraded.append(prop)
            return shown
        return value

    for prop, intent in winners.items():
        chain = [intent['value'], *intent.get('fallback', [])]
        value = next((v for v in chain if supports(prop, v)), None)
        if value is not None:
            applied[prop] = show(prop, value)
            if value != intent['value']:
                degraded.append(prop)
            continue
        if intent['strength'] == 'preferred':
            degraded.append(prop)
            continue
        alternative = next((a for a in intent.get('alternatives', []) if supports(a['property'], a['value'])), None)
        if alternative is None:
            return {'status': 'refused', 'reason': f'required {prop} cannot be presented'}
        applied[alternative['property']] = show(alternative['property'], alternative['value'])
        degraded.append(prop)

    def required(prop):
        return prop in winners and winners[prop]['strength'] == 'required' and prop in applied

    def readable(fg, bg):
        return fg is not None and bg is not None and contrast(fg, bg) >= MIN_CONTRAST

    fg_shown = applied.get('foreground', caps.get('defaultForeground'))
    bg_shown = applied.get('background', caps.get('defaultBackground'))
    if ('foreground' in applied or 'background' in applied) and not readable(fg_shown, bg_shown):
        if 'background' in applied:
            if not required('foreground') and supports('foreground', '#000000'):
                # Replace an unreadable or unknown foreground with black or white.
                if 'foreground' in winners:
                    degraded.append('foreground')
                applied['foreground'] = max(('#000000', '#ffffff'),
                                            key=lambda c: contrast(c, applied['background']))
            elif not required('background'):
                del applied['background']
                degraded.append('background')
                if 'foreground' in applied and not readable(applied['foreground'], caps.get('defaultBackground')):
                    if required('foreground'):
                        return {'status': 'refused', 'reason': 'required colours are unreadable'}
                    del applied['foreground']
                    degraded.append('foreground')
            else:
                return {'status': 'refused', 'reason': 'required colours are unreadable'}
        elif required('foreground'):
            return {'status': 'refused', 'reason': 'required foreground is unreadable on the default background'}
        else:
            del applied['foreground']
            degraded.append('foreground')
    result = {'status': 'degraded' if degraded else 'applied', 'applied': applied,
              'degraded': sorted(set(degraded)), 'overridden': sorted(set(overridden))}
    if refused_program:
        result['refusedProgram'] = sorted(set(map(str, refused_program)))
    return result


COLOUR_PROPERTIES = ('background', 'foreground')
ESC, BEL, CAN, SUB, ST = 0x1b, 0x07, 0x18, 0x1a, 0x9c
MAX_OSC = 1 << 20
REPLACEMENT = '\ufffd'.encode()
# Introducers of string controls other than OSC: DCS, SOS, PM and APC.
STRING_FINALS = {ord('P'), ord('X'), ord('^'), ord('_')}
C1_STRING = {0x90: 'string', 0x98: 'string', 0x9e: 'string', 0x9f: 'string', 0x9d: 'osc'}
OSC_COLOUR = {10: 'foreground', 11: 'background'}
OSC_RESET = {110: 'foreground', 111: 'background'}


def parse_colour(value):
    """Normalise an X11 colour spec (#rgb..#rrrrggggbbbb or rgb:h/h/h) or None."""
    text = value.decode('ascii', 'replace').lower()
    if re.fullmatch(r'#([0-9a-f]{3}){1,4}', text):
        n = (len(text) - 1) // 3
        parts = [text[1 + i * n:1 + (i + 1) * n] for i in range(3)]
    else:
        match = re.fullmatch(r'rgb:([0-9a-f]{1,4})/([0-9a-f]{1,4})/([0-9a-f]{1,4})', text)
        if not match:
            return None
        parts = list(match.groups())
    return '#' + ''.join(f'{round(int(p, 16) * 255 / (16 ** len(p) - 1)):02x}' for p in parts)


class ProgramFilter:
    r"""Stateful filter between program output and presentations.

    Feed output in any chunking; partial sequences are held until complete.
    In `utf-8` mode C1 controls are their UTF-8 encoding (C2 80-9F) and
    invalid UTF-8 is replaced with U+FFFD, so no bare C1 byte reaches a
    renderer. In `8-bit` mode bytes 80-9F are C1 controls. OSC strings start
    with ESC ] or C1 OSC and end at BEL, ESC \ or C1 ST. CAN, SUB, ESC not
    followed by \ and other C1 controls abort them; other C0 controls inside
    are ignored, as in the DEC parser. DCS, SOS, PM and APC strings are
    removed. Unterminated strings are removed at `close`.
    """

    def __init__(self, permissions=(), encoding='utf-8'):
        if encoding not in ('utf-8', '8-bit'):
            raise ValueError('unknown encoding')
        self.permissions = frozenset(permissions)
        self.encoding = encoding
        self.state = 'ground'
        self.body = bytearray()
        self.pending = b''
        self.removed = []

    def unit(self, data, i):
        """(kind, size, value) of the character at i: byte, c1, invalid or incomplete."""
        lead = data[i]
        if lead < 0x80:
            return 'byte', 1, lead
        if self.encoding == '8-bit':
            return ('c1' if lead <= 0x9f else 'byte'), 1, lead
        size = 2 if 0xc2 <= lead <= 0xdf else 3 if 0xe0 <= lead <= 0xef else 4 if 0xf0 <= lead <= 0xf4 else 0
        if not size:
            return 'invalid', 1, lead
        if i + size > len(data):
            if all(0x80 <= c <= 0xbf for c in data[i + 1:]):
                return 'incomplete', 0, lead
            return 'invalid', 1, lead
        try:
            data[i:i + size].decode('utf-8')
        except UnicodeDecodeError:
            return 'invalid', 1, lead
        if lead == 0xc2 and data[i + 1] <= 0x9f:
            return 'c1', 2, data[i + 1]
        return 'byte', size, lead

    def feed(self, chunk):
        data = self.pending + bytes(chunk)
        self.pending = b''
        out, requests, i = bytearray(), [], 0
        while i < len(data):
            kind, size, value = self.unit(data, i)
            if kind == 'incomplete' or (kind == 'byte' and value == ESC and i + 1 >= len(data)):
                self.pending = data[i:]
                break
            if self.state == 'ground':
                if kind == 'byte' and value == ESC:
                    final = data[i + 1]
                    if final == ord(']') or final in STRING_FINALS:
                        self.start('osc' if final == ord(']') else 'string')
                        i += 2
                        continue
                elif kind == 'c1' and value in C1_STRING:
                    self.start(C1_STRING[value])
                    i += size
                    continue
                elif kind == 'invalid':
                    out += REPLACEMENT
                    self.removed.append('invalid-utf-8')
                    i += 1
                    continue
                out += data[i:i + size]
                i += size
                continue
            if kind == 'byte' and value == BEL and self.state != 'string':
                self.finish(out, requests)
                i += 1
            elif kind == 'byte' and value == ESC and data[i + 1] == ord('\\'):
                self.finish(out, requests)
                i += 2
            elif kind == 'c1' and value == ST:
                self.finish(out, requests)
                i += size
            elif (kind == 'byte' and value in (CAN, SUB)) or kind == 'invalid':
                self.abort('aborted')
                i += 1
            elif (kind == 'byte' and value == ESC) or kind == 'c1':
                self.abort('aborted')  # Reprocessed in ground state.
            elif kind == 'byte' and value < 0x20:
                i += 1
            else:
                if self.state == 'osc' and len(self.body) + size > MAX_OSC:
                    self.state = 'oversize'
                    self.body.clear()
                if self.state == 'osc':
                    self.body += data[i:i + size]
                i += size
        return bytes(out), requests

    def close(self):
        """End of output. An unterminated string is removed, never rendered."""
        held, self.pending = self.pending, b''
        if self.state != 'ground':
            self.abort('unterminated')
            return b'', []
        if held and held != b'\x1b':
            self.removed.append('invalid-utf-8')
            return REPLACEMENT, []
        return held, []

    def start(self, state):
        self.state = state
        self.body.clear()

    def abort(self, reason):
        self.removed.append(reason)
        self.state = 'ground'
        self.body.clear()

    def finish(self, out, requests):
        state, body = self.state, bytes(self.body)
        self.state = 'ground'
        self.body.clear()
        if state != 'osc':
            self.removed.append('string-control' if state == 'string' else 'oversize')
            return
        code, sep, params = body.partition(b';')
        number = int(code) if code.isdigit() else None
        if number in (0, 1, 2) and 'title' in self.permissions:
            out += b'\x1b]' + body + b'\x1b\\'
        elif number in OSC_COLOUR and sep:
            # Successive values apply to successive codes (10;fg;bg).
            for offset, value in enumerate(params.split(b';')):
                prop = OSC_COLOUR.get(number + offset)
                colour = parse_colour(value)
                if prop and value == b'?':
                    requests.append({'query': prop})
                elif prop and colour:
                    requests.append({'property': prop, 'value': colour})
                else:
                    self.removed.append(f'osc {number + offset}')
        elif number in OSC_RESET and not sep:
            requests.append({'property': OSC_RESET[number], 'reset': True})
        elif number == 52:
            self.clipboard(params if sep else None, requests)
        else:
            # Titles without permission, palette (4, 5, 104, 105), hyperlinks (8) and others.
            self.removed.append(f'osc {code.decode("ascii", "replace")}')

    def clipboard(self, params, requests):
        selection, sep, payload = (params or b'').partition(b';')
        request = None
        if sep and re.fullmatch(rb'[cpqs0-7]*', selection):
            request = {'selection': selection.decode('ascii')}
            if payload == b'?':
                request['clipboard'] = 'read'
            elif payload == b'':
                request['clipboard'] = 'clear'
            else:
                try:
                    base64.b64decode(payload, validate=True)
                    request.update(clipboard='write', data=payload.decode('ascii'))
                except (binascii.Error, ValueError):
                    request = None
        wanted = 'clipboard-read' if request and request['clipboard'] == 'read' else 'clipboard-write'
        if request is None or wanted not in self.permissions:
            self.removed.append('osc 52')
            return
        requests.append(request)


def colour_reply(resolved, presentation, query):
    """Answer an OSC 10/11 query from the resolved style, never the native renderer."""
    prop = query['query']
    value = resolved.get('applied', {}).get(prop) or presentation['capabilities'].get(
        'defaultForeground' if prop == 'foreground' else 'defaultBackground')
    if value is None:
        return None
    channels = '/'.join(f'{c * 257:04x}' for c in rgb(value))
    return f'\x1b]{10 if prop == "foreground" else 11};rgb:{channels}\x1b\\'.encode()


def filter_program_output(data, permissions=(), encoding='utf-8'):
    """Filter one complete output buffer. Streams should use `ProgramFilter`."""
    stream = ProgramFilter(permissions, encoding)
    out, requests = stream.feed(data)
    tail, more = stream.close()
    return out + tail, requests + more


def selection_kinds(selection):
    """Clipboard kinds an OSC 52 selection string may write to or read from.

    `c` is the system clipboard, `p` and `s` the primary selection, 0-7 cut
    buffers. An empty selection means `system` in this draft. Ozma-held
    `ring` and `buffer` clipboards accept every selection; `q` (secondary)
    has no mapping.
    """
    kinds = {'ring', 'buffer'}
    for ch in selection or 'c':
        kinds |= {'c': {'system'}, 'p': {'primary-selection'}, 's': {'primary-selection'}}.get(ch, set())
    return kinds


def active_presentation(graph, session_id):
    """The input-capable presentation with the greatest host-assigned `lastActive`."""
    return max(inputs(graph, session_id), key=lambda v: v['lastActive'], default=None)


def clipboard_targets(graph, session_id, direction):
    """Clipboard ids a session copies to (`write`) or pastes from (`read`).

    Default `follow-active`: the clipboard of the presentation currently in
    use. Explicit links may point anywhere in the graph; reaching a linked
    clipboard is still a scoped-access decision.
    """
    session = by_id(graph, 'sessions')[session_id]
    policy = session.get('clipboard', {'mode': 'follow-active'})
    if policy['mode'] == 'linked':
        return [l['clipboard'] for l in policy['links'] if l['direction'] in (direction, 'both')]
    view = active_presentation(graph, session_id)
    return [view['clipboard']] if view and 'clipboard' in view else []


def route_clipboard(graph, session_id, request):
    """Route an OSC 52 request to clipboards of the kinds its selection names."""
    direction = 'read' if request['clipboard'] == 'read' else 'write'
    clipboards = by_id(graph, 'clipboards')
    wanted = selection_kinds(request['selection'])
    targets = [t for t in clipboard_targets(graph, session_id, direction) if clipboards[t]['kind'] in wanted]
    if not targets:
        return {'status': 'refused', 'reason': 'no clipboard of the requested selection for this session'}
    return {'status': 'routed', 'operation': request['clipboard'], 'targets': targets}


def credential_plan(graph, transport_id, usable):
    """Ordered credentials a transport may try for one principal.

    `usable` is the set of credential ids for which the scoped-access
    decision `credential.use` admitted this principal and transport. The plan
    holds references only. `sign-only` material stays with its vault, agent or
    Ozma and signs the challenge there; `secret` material is released to the
    transport's client side and never to presentations or the program.
    """
    transport = by_id(graph, 'transports')[transport_id]
    auth = transport.get('auth')
    if not auth:
        return {'status': 'unmanaged'}
    credentials = by_id(graph, 'credentials')
    plan = [{'credential': ref, 'release': credentials[ref]['release']}
            for ref in auth['credentials'] if ref in usable]
    withheld = [ref for ref in auth['credentials'] if ref not in usable]
    trust = auth.get('hostTrust')
    if transport['provider'] == 'openssh' and trust is None:
        return {'status': 'refused', 'reason': 'host trust unavailable', 'withheld': withheld}
    if trust is not None and trust not in usable:
        return {'status': 'refused', 'reason': 'host trust unavailable', 'withheld': withheld + [trust]}
    if not plan:
        return {'status': 'refused', 'reason': 'no usable credential', 'withheld': withheld}
    result = {'status': 'planned', 'try': plan, 'withheld': withheld}
    if trust is not None:
        result['hostTrust'] = trust
    return result


def substitution(old, new):
    """Observable differences when one transport replaces another."""
    changes = []
    for key in ('kind', 'roaming', 'localEcho', 'scrollback', 'auth'):
        if old.get(key) != new.get(key):
            changes.append({'property': key, 'from': old.get(key), 'to': new.get(key)})
    return changes


TMUX_OPTIONS = {
    'history-limit': ('scrollbackLines', int),
    'window-size': ('sizePolicy', {'smallest': 'smallest', 'latest': 'latest', 'manual': 'fixed'}.__getitem__),
    'default-terminal': ('term', str),
}


def tmux_words(line):
    """Split one tmux.conf line into words, or None if outside the draft subset.

    A `#` starts a comment only at the start of an unquoted word. Command
    separators, escapes, expansions and continuations are not interpreted.
    """
    words, word, quote, started = [], [], None, False
    for ch in line:
        if quote:
            if ch == quote:
                quote = None
            elif ch in '\\$' and quote == '"':
                return None
            else:
                word.append(ch)
            continue
        if ch in ' \t':
            if started:
                words.append(''.join(word))
                word, started = [], False
            continue
        if ch == '#' and not started:
            break
        if ch in ';\\$~{}%':
            return None
        if ch in '\'"':
            quote = ch
        else:
            word.append(ch)
        started = True
    if quote:
        return None
    if started:
        words.append(''.join(word))
    return words


def tmux_replacement(conf):
    """Map a tmux.conf onto Ozma persistence settings, or refuse.

    Same-dialect export keeps every byte; this is the separate question of
    whether Ozma can take over the configuration. Any directive without a
    declared mapping is reported, never ignored.
    """
    settings, unsupported = {}, []
    for number, line in enumerate(conf.decode('utf-8').split('\n'), 1):
        words = tmux_words(line)
        if words == []:
            continue
        if words and words[0] in ('set', 'set-option') and len(words) >= 3:
            flags = [w for w in words[1:] if w.startswith('-')]
            arguments = [w for w in words[1:] if not w.startswith('-')]
            if set(flags) <= {'-g'} and len(arguments) == 2 and arguments[0] in TMUX_OPTIONS:
                name, value = arguments
                key, convert = TMUX_OPTIONS[name]
                try:
                    if convert is not int or (value.isascii() and value.isdecimal()):
                        settings[key] = convert(value)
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
    """Map alacritty TOML onto user style intents, or refuse naming each key."""
    intents, unsupported = [], []

    def walk(table, path):
        for key, value in table.items():
            here = (*path, key)
            name = '.'.join(here)
            if isinstance(value, dict):
                walk(value, here)
            elif here not in ALACRITTY or not isinstance(value, str):
                unsupported.append(name)
            elif ALACRITTY[here] == 'font':
                intents.append({'property': 'font', 'value': value, 'strength': 'preferred'})
            else:
                match = re.fullmatch(r'(?:#|0x)([0-9a-fA-F]{6})', value)
                if not match:
                    unsupported.append(f'{name} = {value!r}')
                    continue
                intents.append({'property': ALACRITTY[here], 'value': '#' + match.group(1).lower(),
                                'strength': 'preferred'})
    walk(tomllib.loads(conf.decode('utf-8')), ())
    if unsupported:
        raise Unsupported(', '.join(unsupported))
    return intents


SSH_KEYS = {'hostname', 'user', 'port', 'proxyjump'}


def ssh_replacement(conf):
    """Map ssh_config Host blocks onto transport targets, or refuse.

    As in OpenSSH, the first value obtained for an option wins, including
    across repeated `Host` blocks for the same name.
    """
    hosts, current, unsupported = {}, None, []
    for number, line in enumerate(conf.decode('utf-8').split('\n'), 1):
        text = line.strip()
        if not text or text.startswith('#'):
            continue
        key, _, value = re.sub(r'[ \t]*=[ \t]*|[ \t]+', ' ', text, count=1).partition(' ')
        key, value = key.lower(), value.strip()
        plain = value and not set(value) & set('#"\'%$\\ \t')
        if key == 'host' and plain and not set(value) & set('*?!,'):
            current = hosts.setdefault(value, {})
        elif key in SSH_KEYS and current is not None and plain:
            current.setdefault(key, value)
        else:
            unsupported.append(f'line {number}: {text}')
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
