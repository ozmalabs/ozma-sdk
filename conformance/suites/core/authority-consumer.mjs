// SPDX-License-Identifier: MIT
// Independent consumer of the bounded release and receipt policy, not a grant issuer.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {isDeepStrictEqual as equal} from 'node:util';

const load = name => JSON.parse(readFileSync(new URL(`../../golden/${name}.json`, import.meta.url)));
const vectors = load('authority-boundaries');

test('release requires a current agreement for the exact session and resource', () => {
  for (const row of vectors.read) {
    const [actor, role, control, request, decision] = load('scoped-access-read');
    if (row.sessionMesh) actor.session.mesh = row.sessionMesh;
    const allowed = decision.outcome === 'admitted' && equal(actor.session, decision.session)
      && equal(actor.subject, role.subject) && equal(actor.subject, decision.subject)
      && equal(request.target, decision.target) && equal(request.target.object, role.resourceScope)
      && equal(request.target.object, control.resourceScope)
      && (row.bindingStatus ?? role.status) === 'active' && (row.effect ?? control.effect) === 'grant'
      && decision.asOf <= row.at && row.at < decision.expiresAt
      && [role, control].every(item => item.validFrom <= row.at && row.at < item.expiresAt);
    assert.equal(allowed ? 'observed' : 'denied', row.outcome, row.id);
  }
});

test('receipt lookup is instance scoped and reauthorized before existence checks', () => {
  const receipts = new Map([['request-1', 'committed']]);
  for (const row of vectors.receipt) {
    const lookup = id => row.instance === 'first' && !row.revoked ? receipts.get(id) : 'denied';
    assert.equal(lookup('request-1'), row.outcome, row.id);
    if (row.outcome === 'denied') assert.equal(lookup('missing'), row.outcome, row.id);
  }
});
