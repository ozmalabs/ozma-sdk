# SPDX-License-Identifier: MIT
"""Reference checks for boot-integrity claims: structure only, never trust.

`verify` rejects records that contradict themselves. `relies` is a pinned
relying-party rule for the conformance vectors, not a general appraiser: it
cannot check signatures, measurements or that a named verifier really ran.
"""
import json
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/core/boot-integrity-claim-v1.schema.json'
SUPPORTED_DIGESTS = {'sha256', 'sha384', 'sha512', 'sha3-256', 'sha3-512'}
CORE_MODES = {'protected', 'flexible', 'development', 'unknown'}
CLEARED = {'authorized', 'applied', 'verified'}


def key(ref):
    return ref['mesh'], ref['id']


def verify(doc):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(doc)
    obs, claim = doc['observation'], doc['claim']
    if obs['validUntil'] <= obs['observedAt']:
        raise ValueError('observation validity window is empty or inverted')
    if claim['mode'] == 'unknown' and claim['status'] == 'appraised':
        raise ValueError('an unknown mode cannot be appraised')
    if claim['mode'] != 'flexible' and 'effectiveControls' in claim:
        raise ValueError('effectiveControls apply only to flexible mode')

    gens = {}
    for g in doc['generations']:
        if g['id'] in gens:
            raise ValueError(f'generation {g["id"]} appears in more than one role')
        algorithm = g['digest'].split(':', 1)[0]
        if algorithm not in SUPPORTED_DIGESTS:
            raise ValueError(f'generation {g["id"]}: unsupported digest algorithm {algorithm}')
        gens[g['id']] = g
    active = [g for g in doc['generations'] if g['role'] == 'active']
    if len(active) != 1:
        raise ValueError('exactly one active generation is required')
    if [g for g in doc['generations'] if g['role'] == 'trial'][1:]:
        raise ValueError('at most one trial generation')

    appraisal = doc.get('appraisal')
    if appraisal:
        if not obs['observedAt'] <= appraisal['appraisedAt'] < obs['validUntil']:
            raise ValueError('appraisal falls outside the observation window')
        covered = {key(r) for r in appraisal['evidence']}
        for ref in active[0].get('bootEvidence', []):
            if key(ref) not in covered:
                raise ValueError('active boot evidence was not covered by the appraisal')
    if claim['status'] == 'appraised' and not active[0].get('bootEvidence'):
        raise ValueError('an appraised claim needs boot evidence for the active generation')

    ids = set()
    for t in doc['transitions']:
        if t['id'] in ids:
            raise ValueError(f'duplicate transition {t["id"]}')
        ids.add(t['id'])
        if t['from'] == t['to']:
            raise ValueError(f'transition {t["id"]} changes nothing')
        if t['kind'] == 'mode' and t['from']['mode'] == t['to']['mode']:
            raise ValueError(f'mode transition {t["id"]} keeps the same mode')
        if t['kind'] in ('activation', 'rollback') and t['from']['generation'] == t['to']['generation']:
            raise ValueError(f'{t["kind"]} {t["id"]} keeps the same generation')
        if t['base'] != t['from']['generation']:
            raise ValueError(f'transition {t["id"]}: base must be the prior generation')
        if t['recordedAt'] > obs['observedAt']:
            raise ValueError(f'transition {t["id"]} is recorded after this observation')
        blocked = [d for d in t['duties'] if d['outcome'] == 'blocked']
        unmet = [d for d in t['duties'] if d['outcome'] != 'verified']
        if blocked and t['status'] not in ('denied', 'requested'):
            raise ValueError(f'transition {t["id"]}: a blocked duty must deny or hold the transition')
        if unmet and t['status'] in ('applied', 'verified'):
            raise ValueError(f'transition {t["id"]}: duties must be verified before it applies')
        for d in t['duties']:
            if d['outcome'] == 'verified' and not d.get('evidence'):
                raise ValueError(f'transition {t["id"]}: verified duty {d["id"]["id"]} has no evidence')
        if t['status'] == 'verified':
            if not t['receipts']:
                raise ValueError(f'transition {t["id"]}: verified needs enforcement receipts')

    # The latest verified transition must describe the state this record claims.
    verified = sorted((t for t in doc['transitions'] if t['status'] == 'verified'), key=lambda t: t['recordedAt'])
    if verified:
        last = verified[-1]['to']
        if last['generation'] != active[0]['id'] or last['mode'] != claim['mode']:
            raise ValueError('latest verified transition disagrees with the claimed mode or active generation')
        if claim['status'] != 'appraised':
            raise ValueError('a verified transition needs a fresh appraised claim')


def relies(doc, now, required_mode, trusted_verifiers, policy, images):
    """Whether a pinned relying party may treat `required_mode` as established.

    `images` is the set of (digest, signer mesh, signer id) the policy accepts
    for the active generation.
    """
    try:
        verify(doc)
    except (ValueError, ValidationError):
        return False
    obs, claim, appraisal = doc['observation'], doc['claim'], doc.get('appraisal')
    active, = [g for g in doc['generations'] if g['role'] == 'active']
    return (claim['status'] == 'appraised'
            and claim['mode'] == required_mode
            and required_mode in CORE_MODES
            and obs['observedAt'] <= now < obs['validUntil']
            and obs['revocation']['state'] == 'current'
            and key(appraisal['verifier']) in trusted_verifiers
            and appraisal['policy'] == policy
            and (active['digest'], *key(active['signer'])) in images
            and not any(t['status'] == 'uncertain' for t in doc['transitions']))
