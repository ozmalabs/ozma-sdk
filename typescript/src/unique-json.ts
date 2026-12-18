// SPDX-License-Identifier: MIT
// Reject repeated object names before JSON.parse's last-member-wins behavior can
// hide conflicting provider values from schema and subject checks.
export function parseUniqueJson(text: string): unknown {
  let i = 0;
  const ws = () => { while (i < text.length && /\s/.test(text[i]!)) i++; };
  const string = (): string => {
    const start = i++;
    while (i < text.length) {
      if (text[i] === '\\') { i += 2; continue; }
      if (text[i++] === '"') return JSON.parse(text.slice(start, i));
    }
    throw new SyntaxError('Invalid JSON string');
  };
  const value = (): void => {
    ws();
    if (text[i] === '{') {
      i++; ws(); const keys = new Set<string>();
      if (text[i] === '}') { i++; return; }
      while (true) {
        ws(); if (text[i] !== '"') throw new SyntaxError('Invalid JSON object');
        const key = string(); if (keys.has(key)) throw new SyntaxError('Duplicate JSON member'); keys.add(key);
        ws(); if (text[i++] !== ':') throw new SyntaxError('Invalid JSON object'); value(); ws();
        const delimiter = text[i++]; if (delimiter === '}') return; if (delimiter !== ',') throw new SyntaxError('Invalid JSON object');
      }
    }
    if (text[i] === '[') {
      i++; ws(); if (text[i] === ']') { i++; return; }
      while (true) { value(); ws(); const delimiter = text[i++]; if (delimiter === ']') return; if (delimiter !== ',') throw new SyntaxError('Invalid JSON array'); }
    }
    if (text[i] === '"') { string(); return; }
    const token = /^(?:true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(text.slice(i));
    if (!token) throw new SyntaxError('Invalid JSON value'); i += token[0].length;
  };
  value(); ws(); if (i !== text.length) throw new SyntaxError('Trailing JSON data');
  return JSON.parse(text);
}
