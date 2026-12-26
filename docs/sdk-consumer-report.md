# Compare SDK consumer observations offline

Run this synthetic example from the SDK root with Python 3.10+. It creates
temporary inputs, runs the [report CLI](../tools/sdk_consumer_report.py) and
checks the results. The CLI executes no consumer operations and grants no
authority. It cannot authenticate an owner or prove that an operation ran.

```sh
python3 -B - <<'PY'
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    expected, observed = Path(tmp) / 'expected.json', Path(tmp) / 'observed.json'
    bindings = [dict(consumer=c, owner=c+'-owner', owner_revision='r1',
                     sdk_revision='r2', consumer_revision='r3',
                     operation='resource-lease.request', direction='consumer_to_sdk',
                     scope='offline:lease', target=c+'/client', artifact_digest='a'*64,
                     expires_at_ms=101, max_age_ms=50)
                for c in ('studio', 'ozagia', 'ozmaos', 'controller')]
    expected.write_text(json.dumps({'format': 'org.ozma.sdk-consumer-expectations/1',
                                    'bindings': bindings}), encoding='utf-8')
    rows = [dict(b, status='observed', observed_at_ms=50) for b in bindings[:3]]
    rows[1]['expires_at_ms'] = 100
    rows[2]['target'] = 'other/client'
    observed.write_text(json.dumps({'format': 'org.ozma.sdk-consumer-observations/1',
                                    'observations': rows}), encoding='utf-8')
    cmd = [sys.executable, '-B', 'tools/sdk_consumer_report.py', '--now-ms', '100',
           '--expectations', expected, '--observation', observed]
    run = subprocess.run(cmd, capture_output=True, check=True)
    report = json.loads(run.stdout)
    states = {r['consumer']: r['state'] for r in report['results']}
    print(run.returncode, report['all_matched'], states)
    assert states == {'studio': 'matched', 'ozagia': 'stale',
                      'ozmaos': 'mismatch', 'controller': 'unknown'}
    assert report['all_matched'] is False and report['executed'] is False
    assert report['authority'] == 'none; offline comparison only'
    digest = hashlib.sha256(observed.read_bytes()).hexdigest()
    assert report['raw_digests']['expectations'] == hashlib.sha256(expected.read_bytes()).hexdigest()
    assert report['raw_digests']['observation_files'][0]['sha256'] == digest
    for row in report['results']:
        assert row['raw_digests'] == ([] if row['state'] == 'unknown' else [digest])
        assert row['mismatches'] == (['target'] if row['consumer'] == 'ozmaos' else [])
    duplicate = subprocess.run(cmd + ['--observation', observed], capture_output=True)
    assert duplicate.returncode == 2 and 'error' in json.loads(duplicate.stdout)
PY
```

**Exit 0** means the comparison succeeded. Check `all_matched` separately:
here it is `false`. At Unix time 100 ms, Studio matches exactly at the age
limit. Ozagia expires at 100, so it is stale. OzmaOS is fresh but its
`mismatches` lists `target`. Controller has no observation, so the CLI reports
`unknown` with no digest. The tighter age and expiry limits apply. A supplied
`skipped` row remains `skipped`.

Supply each expected consumer exactly once. Repeat `--observation` for
different files with disjoint consumers. Repeating the same rows produces
**exit 2** with a JSON error. Raw SHA-256 digests cover the exact input file
bytes, including whitespace. Rows from one file share its digest; the
`artifact_digest` field is a separate binding supplied for comparison.

Only this fixture derives observations from expectations. For review, fix
expectations independently and use owner-supplied observations. Even four
matches establish only agreement of the supplied fields and freshness bounds.
