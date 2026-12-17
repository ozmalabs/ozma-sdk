// SPDX-License-Identifier: MIT
// Both the physical terminal and the one in the scene use this grammar.
export const help = 'list [page] | point N | pip | rue | ask TEXT | confirm | refresh | quit';
export function lines(s) {
  const stale = !s.online || (s.point && s.point.revision !== s.revision);
  return [
    `BOARD ${s.revision.slice(0, 8)}  /  ${s.agent}  /  ${s.receipts.length} local reviews`,
    s.point
      ? `${s.point.id} @ ${s.point.revision.slice(0, 8)}${stale ? '  STALE' : ''}`
      : 'No task selected',
    ...s.history.slice(-4).map((row) => `${row.who}> ${row.text}`),
  ];
}
export function command(line, s) {
  const [verb, ...args] = line.trim().split(/\s+/);
  switch (verb.toLowerCase()) {
    case 'quit':
      return { quit: true };
    case 'refresh':
    case '':
      return {};
    case 'list': {
      const page = Number(args[0] || 1),
        start = (page - 1) * 6;
      if (!Number.isSafeInteger(page) || page < 1 || start >= s.tasks.length)
        return { output: ['No such page'] };
      return {
        output: [
          `Page ${page}/${Math.ceil(s.tasks.length / 6)} · ${s.revision.slice(0, 8)}`,
          ...s.tasks
            .slice(start, start + 6)
            .map((t, i) => `${start + i + 1} ${t.id} ${t.readiness}`),
        ],
      };
    }
    case 'point': {
      const t = s.tasks[Number(args[0]) - 1];
      return t
        ? { action: { type: 'point', id: t.id, revision: s.revision } }
        : { output: ['Use list, then point NUMBER'] };
    }
    case 'pip':
    case 'rue':
      return { action: { type: 'talk', agent: verb.toLowerCase() === 'pip' ? 'build' : 'review' } };
    case 'confirm':
      return {
        action: { type: 'confirm', id: s.point?.id, revision: s.point?.revision, confirm: true },
      };
    case 'ask':
      return { action: { type: 'ask', text: args.join(' ') } };
    default:
      return { output: [help] };
  }
}
