# SPDX-License-Identifier: MIT
"""Reference reader for BPF frame mapping v1 descriptors and key schedule 01."""
import hashlib
import hmac
import struct

PROFILE = b'org.ozma.bpf-frame-mapping/1'
SEQUENCE_WIDTHS = {2, 4, 8}


def parse(octets):
    """Return the descriptor fields, or raise ValueError. Never ignores octets."""
    def take(n):
        nonlocal pos
        if pos + n > len(octets):
            raise ValueError('truncated descriptor')
        part = octets[pos:pos + n]
        pos += n
        return part

    pos = 0
    if take(4) != b'OZBF':
        raise ValueError('bad magic')
    fmt, abi, carrier, direction, suite, schedule = take(6)
    if (fmt, abi, suite, schedule) != (1, 1, 1, 1):
        raise ValueError('unknown format, ABI, suite or key schedule')
    if carrier not in (1, 2) or direction not in (1, 2, 3):
        raise ValueError('unknown carrier class or direction')
    flows, mtu, max_frame, window, retention, timeout = struct.unpack('>HHHHHH', take(12))
    retransmissions = take(1)[0]
    reassembly, map_memory, slots = struct.unpack('>III', take(12))
    if not 1 <= flows <= 1024 or not 1 <= window <= 4096:
        raise ValueError('flow count or replay window out of range')
    if carrier == 1 and not 0 < max_frame <= mtu:
        raise ValueError('maximum frame exceeds datagram MTU')
    if carrier == 2 and (mtu, window, retention, timeout, retransmissions) != (0, 1, 0, 0, 0):
        raise ValueError('stream carrier needs MTU 0, window 1 and no retention')
    if not 1 <= slots <= 1 << 20:
        raise ValueError('instruction slots out of range')
    if reassembly < max_frame:
        raise ValueError('reassembly below maximum frame')
    if retention > window:
        raise ValueError('retention limit exceeds replay window')
    if retention and (direction != 3 or not 1 <= timeout <= 60000):
        raise ValueError('retention needs direction 03 and a timeout')
    if not retention and (timeout or retransmissions):
        raise ValueError('timeout or retransmissions without retention')
    if retransmissions > 15:
        raise ValueError('too many retransmissions')
    length = take(1)[0]
    if length == 0:
        raise ValueError('empty edge contract')
    contract = take(length).decode('utf-8')
    revision, = struct.unpack('>I', take(4))
    template = parse_template(take(take(1)[0]), carrier, flows)
    size, = struct.unpack('>I', take(4))
    obj = take(size)
    header = sum(n if kind != 'const' else len(n) for kind, n in template)
    if dict(template).get('flow') == 1 and flows > 256:
        raise ValueError('flow count exceeds 1-octet flow item')
    if max_frame < header + 16:
        raise ValueError('maximum frame below header plus tag')
    if pos != len(octets):
        raise ValueError('trailing octets')
    return {
        'carrier': carrier, 'direction': direction, 'flows': flows, 'mtu': mtu,
        'max_frame': max_frame, 'replay_window': window, 'retention': retention,
        'timeout_ms': timeout, 'retransmissions': retransmissions, 'reassembly': reassembly,
        'map_memory': map_memory, 'instruction_slots': slots,
        'contract': contract, 'revision': revision, 'template': template,
        'object': obj, 'key': hashlib.sha256(octets).digest(),
    }


def parse_template(octets, carrier, flows):
    if not 1 <= len(octets) <= 64:
        raise ValueError('template length out of range')
    items, pos, size = [], 0, 0
    while pos < len(octets):
        code = octets[pos]
        if code == 1:
            n = octets[pos + 1] if pos + 1 < len(octets) else 0
            const = octets[pos + 2:pos + 2 + n]
            if n == 0 or len(const) != n:
                raise ValueError('bad constant item')
            items.append(('const', bytes(const)))
            pos, size = pos + 2 + n, size + n
        elif code in (2, 3):
            if pos + 1 >= len(octets):
                raise ValueError('truncated template item')
            width = octets[pos + 1]
            if width not in ((1, 2) if code == 2 else SEQUENCE_WIDTHS):
                raise ValueError('bad item width')
            items.append(('flow' if code == 2 else 'sequence', width))
            pos, size = pos + 2, size + width
        elif code == 4:
            items.append(('length', 2))
            pos, size = pos + 1, size + 2
        else:
            raise ValueError('unknown template item')
    kinds = [kind for kind, _ in items if kind != 'const']
    if kinds.count('sequence') != 1 or len(kinds) != len(set(kinds)):
        raise ValueError('template needs one sequence item and no repeats')
    if flows > 1 and 'flow' not in kinds:
        raise ValueError('template needs a flow item')
    if carrier == 2 and 'length' not in kinds:
        raise ValueError('stream carrier needs a length item')
    if size > 64:
        raise ValueError('rendered header exceeds 64 octets')
    return items


def flow_keys(secret, descriptor_key, direction, flow):
    """Key schedule 01: HKDF-SHA256 to a 32-octet key and 16-octet nonce seed."""
    prk = hmac.new(descriptor_key, secret, hashlib.sha256).digest()
    info = PROFILE + b'\x00' + bytes([direction]) + struct.pack('>H', flow)
    okm, block = b'', b''
    for counter in (1, 2):
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        okm += block
    return okm[:32], okm[32:48]
