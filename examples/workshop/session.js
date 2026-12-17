// SPDX-License-Identifier: MIT
import { createHash } from 'node:crypto';

export const agents = [
  { id: 'build', name: 'Pip', role: 'Build engineer' },
  { id: 'review', name: 'Rue', role: 'Reviewer' },
];

export function demo(version = 1) {
  return {
    schema: 'ozagia.portfolio.v1',
    snapshot_digest: `demo-${version}`,
    tasks: [
      {
        id: 'sdk:pilot:T2',
        project: 'sdk',
        local_id: 'T2',
        status: 'open',
        readiness: 'blocked',
        summary: `Live console bridge · revision ${version}`,
        blockers: version === 1 ? ['sdk:pilot:I1', 'sdk:pilot:T0'] : ['sdk:pilot:T0'],
      },
      {
        id: 'sdk:pilot:I1',
        project: 'sdk',
        local_id: 'I1',
        status: 'candidate',
        readiness: 'unknown',
        summary: 'Verify mandatory presentation rules',
        blockers: [],
      },
      {
        id: 'sdk:pilot:T0',
        project: 'sdk',
        local_id: 'T0',
        status: 'open',
        readiness: 'unknown',
        summary: 'Describe adapter capabilities',
        blockers: [],
      },
    ],
  };
}

function clean(s) {
  if (typeof s !== 'string') throw Error('Invalid text');
  return s.replace(/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/g, ' ').trim();
}

// Only a narrow, display-safe projection leaves the server. Never infer a graph
// grant from a task status, or select among duplicate qualified identifiers.
function project(graph) {
  if (
    graph.schema !== 'ozagia.portfolio.v1' ||
    graph.ok === false ||
    !clean(graph.snapshot_digest) ||
    !Array.isArray(graph.tasks) ||
    graph.tasks.length > 5000
  )
    throw Error('Invalid portfolio');
  const seen = new Set(),
    ambiguous = new Set();
  const tasks = graph.tasks
    .map((t) => {
      if (!clean(t.id) || clean(t.id) !== t.id || !Array.isArray(t.blockers))
        throw Error('Invalid task');
      if (seen.has(t.id)) ambiguous.add(t.id);
      seen.add(t.id);
      return {
        id: t.id,
        label: `${clean(t.project)} / ${clean(t.local_id)}`,
        summary: clean(t.summary).slice(0, 320),
        status: clean(t.status),
        readiness: clean(t.readiness),
        blockers: t.blockers.map(clean),
      };
    })
    .filter((t) => !ambiguous.has(t.id));
  if (!tasks.length) throw Error('No unambiguous tasks');
  const revision = createHash('sha256')
    .update(JSON.stringify([graph.snapshot_digest, tasks]))
    .digest('hex');
  return { revision, tasks, ambiguous: ambiguous.size };
}

export function workshop(graph, fixture = false) {
  let board = project(graph),
    point = null,
    agent = 'build',
    turn = 0,
    online = true,
    version = 1;
  const receipts = new Map(),
    history = [];
  function say(who, text) {
    history.push({ who, text, turn: ++turn });
    if (history.length > 64) history.shift();
  }
  const stale = () => !online || point?.revision !== board.revision;
  const state = () => ({
    ...board,
    point,
    agent,
    turn,
    online,
    fixture,
    agents,
    history: [...history],
    receipts: [...receipts.values()],
  });
  function replace(next) {
    const update = project(next);
    if (!online || board.revision !== update.revision) {
      board = update;
      online = true;
      say(
        'system',
        point
          ? 'Board updated. Your reference is pinned. Inspect the latest revision before review.'
          : 'Board updated.',
      );
    }
  }
  function unavailable() {
    if (online) say('system', 'Source unavailable. Review is suspended.');
    online = false;
  }
  function act(cmd) {
    if (cmd.type === 'confirm') {
      if (!online || !point || point.id !== cmd.id || cmd.revision !== point.revision || stale())
        throw Error('Stale reference. Inspect the latest revision.');
      const key = JSON.stringify([point.id, point.revision]);
      if (receipts.has(key)) return state();
      if (cmd.turn !== turn || agent !== 'review' || cmd.confirm !== true)
        throw Error('Confirm the current handoff with Rue.');
      const receipt = { number: receipts.size + 1, id: point.id, revision: point.revision };
      receipts.set(key, receipt);
      say(
        'review',
        `Local review #${receipt.number} recorded for ${point.label}. No external dispatch.`,
      );
      return state();
    }
    if (cmd.turn !== turn) throw Error('Session changed. Check the latest conversation.');
    switch (cmd.type) {
      case 'point': {
        const task = board.tasks.find((t) => t.id === cmd.id);
        if (!online || !task || cmd.revision !== board.revision)
          throw Error('Select a current task.');
        point = { ...task, revision: board.revision };
        say('user', `Pointing to ${task.id} @ ${point.revision.slice(0, 8)}`);
        break;
      }
      case 'talk':
        if (!agents.some((a) => a.id === cmd.agent)) throw Error('Unknown agent');
        agent = cmd.agent;
        say(
          agent,
          agent === 'build'
            ? 'I can trace the blockers on your board. Select a task and ask me why.'
            : 'Show me the change. I can record a local review request after you confirm it.',
        );
        break;
      case 'ask': {
        const q = clean(cmd.text);
        if (!q || q.length > 500) throw Error('Ask a question of up to 500 characters.');
        say('user', q);
        let answer = 'Ask about blockers, status, scope or the next step.';
        if (!point) answer = 'Point to a task on the board first.';
        else if (stale()) answer = 'That reference is out of date. Select the current task again.';
        else if (/block|why|depend|next/i.test(q))
          answer = point.blockers.length
            ? `${point.label} depends on ${point.blockers.join(', ')}. Check the evidence for ${point.blockers[0]} first.`
            : `No listed blockers. Readiness: ${point.readiness}. This is not approval to execute.`;
        else if (/status|progress|state/i.test(q))
          answer = `${point.label}: ${point.status}. Readiness: ${point.readiness}.`;
        else if (/what|scope|explain/i.test(q)) answer = point.summary;
        else if (/review|handoff/i.test(q))
          answer = 'Select Rue and explicitly confirm a local review. Chat never submits it.';
        say(agent, answer);
        break;
      }
      case 'advance':
        if (!fixture) throw Error('Only the sample board can simulate updates.');
        replace(demo(++version));
        break;
      default:
        throw Error('Unknown interaction');
    }
    return state();
  }
  say('build', 'Welcome to the workshop. Point to a task and ask me what’s blocking it.');
  return { state, act, replace, unavailable };
}
