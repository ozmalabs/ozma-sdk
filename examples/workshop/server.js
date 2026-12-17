// SPDX-License-Identifier: MIT
import { createServer } from 'node:http';
import { readFileSync } from 'node:fs';
import { randomBytes } from 'node:crypto';
import { demo, workshop } from './session.js';

const path = process.argv[2];
const load = () => JSON.parse(readFileSync(path, 'utf8'));
const room = workshop(path ? load() : demo(), !path);
const token = randomBytes(24).toString('hex');
const port = Number(process.env.PORT || 8743);
const origin = `http://127.0.0.1:${port}`;
const files = {
  '/': 'index.html',
  '/app.js': 'app.js',
  '/world.js': 'world.js',
  '/commands.js': 'commands.js',
  '/style.css': 'style.css',
  '/three.module.js': 'node_modules/three/build/three.module.js',
  '/three.core.js': 'node_modules/three/build/three.core.js',
};
const refresh = () => {
  if (!path) return;
  try {
    room.replace(load());
  } catch {
    room.unavailable();
  }
};
createServer(async (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader(
    'Content-Security-Policy',
    "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
  );
  if (
    req.headers.host !== `127.0.0.1:${port}` ||
    (req.headers.origin && req.headers.origin !== origin)
  )
    return res.writeHead(403).end();
  if (req.method === 'GET' && Object.hasOwn(files, req.url)) {
    const file = files[req.url];
    res.setHeader(
      'Content-Type',
      file.endsWith('.js')
        ? 'text/javascript'
        : file.endsWith('.css')
          ? 'text/css'
          : 'text/html; charset=utf-8',
    );
    try {
      return res.end(readFileSync(new URL(file, import.meta.url)));
    } catch {
      return res.writeHead(404).end();
    }
  }
  if (req.url !== '/session' || req.headers.authorization !== `Bearer ${token}`)
    return res.writeHead(403).end();
  res.setHeader('Content-Type', 'application/json');
  try {
    if (req.method === 'GET') {
      refresh();
      const state = room.state();
      if (req.headers['if-none-match'] === `"${state.turn}"`) return res.writeHead(304).end();
      return res.end(JSON.stringify(state));
    }
    if (req.method !== 'POST') return res.writeHead(405).end();
    let body = '';
    req.setEncoding('utf8');
    for await (const chunk of req) {
      body += chunk;
      if (body.length > 8192) return res.writeHead(413).end();
    }
    refresh();
    res.end(JSON.stringify(room.act(JSON.parse(body))));
  } catch (error) {
    res.writeHead(409).end(JSON.stringify({ error: error.message }));
  }
}).listen(port, '127.0.0.1', () =>
  console.log(`Open ${origin}/#${token}\nTerminal: WORKSHOP_TOKEN=${token} npm run terminal`),
);
