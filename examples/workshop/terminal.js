// SPDX-License-Identifier: MIT
import { createInterface } from 'node:readline/promises';
import { command, help, lines } from './commands.js';
let state;
async function sync(cmd) {
  const response = await fetch(`http://127.0.0.1:${Number(process.env.PORT || 8743)}/session`, {
    method: cmd ? 'POST' : 'GET',
    headers: { authorization: `Bearer ${process.env.WORKSHOP_TOKEN}` },
    body: cmd ? JSON.stringify({ turn: state.turn, ...cmd }) : undefined,
  });
  if (response.status === 403)
    throw Error('Use the terminal command printed by the workshop server.');
  const data = await response.json();
  if (!response.ok) {
    console.error(data.error);
    return sync();
  }
  state = data;
  console.log(lines(state).join('\n'));
}
await sync();
const io = createInterface({ input: process.stdin, output: process.stdout });
console.log(help);
for await (const line of io) {
  const { quit, output, action } = command(line, state);
  if (quit) break;
  if (output) console.log(output.join('\n'));
  else await sync(action);
}
