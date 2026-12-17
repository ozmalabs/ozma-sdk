// SPDX-License-Identifier: MIT
import * as T from '/three.module.js';
import { lines, help } from './commands.js';

export function workshop(canvas, talk, point, openTerminal) {
  const renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
  renderer.shadowMap.enabled = true;
  const scene = new T.Scene(),
    camera = new T.OrthographicCamera();
  camera.position.set(6, 9, 14);
  camera.lookAt(0, 1, 0);
  const sun = new T.DirectionalLight(0xffebcd, 2.4);
  sun.position.set(4, 10, 5);
  sun.castShadow = true;
  Object.assign(sun.shadow.camera, { left: -10, right: 10, top: 10, bottom: -10 });
  sun.shadow.mapSize.set(1024, 1024);
  scene.add(sun, new T.HemisphereLight(0xe4faff, 0x9e80a8, 1.9));
  const cube = new T.BoxGeometry(),
    materials = new Map(),
    targets = [];
  function box(parent, x, y, z, w, h, d, color) {
    if (!materials.has(color))
      materials.set(color, new T.MeshStandardMaterial({ color, roughness: 0.76 }));
    const mesh = new T.Mesh(cube, materials.get(color));
    mesh.scale.set(w, h, d);
    mesh.position.set(x, y, z);
    mesh.receiveShadow = mesh.castShadow = true;
    parent.add(mesh);
    return mesh;
  }
  function sign(parent, text, x, y, z, w, bg = '#122330', fg = '#aff6e2') {
    const sheet = document.createElement('canvas');
    sheet.width = 512;
    sheet.height = 96;
    const ctx = sheet.getContext('2d'),
      texture = new T.CanvasTexture(sheet);
    texture.colorSpace = T.SRGBColorSpace;
    const sprite =
      parent === board
        ? new T.Mesh(new T.PlaneGeometry(), new T.MeshBasicMaterial({ map: texture }))
        : new T.Sprite(new T.SpriteMaterial({ map: texture }));
    sprite.position.set(x, y, z);
    sprite.scale.set(w, (w * 96) / 512, 1);
    parent.add(sprite);
    sprite.setText = (value) => {
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, 512, 96);
      ctx.textAlign = 'center';
      ctx.fillStyle = fg;
      ctx.font = 'bold 52px monospace';
      ctx.fillText(value, 256, 66, 480);
      texture.needsUpdate = true;
    };
    sprite.setText(text);
    return sprite;
  }
  const steel = 0x314457,
    dark = 0x172638,
    mint = 0x56e1c7,
    gold = 0xffbb52,
    wood = 0xb8784c;
  box(scene, 0, -0.34, 0, 12.4, 0.58, 9.4, dark);
  for (let x = -5; x <= 5; x++)
    for (let z = -4; z <= 4; z++)
      box(scene, x, -0.055, z, 0.98, 0.1, 0.98, (x + z) % 2 ? 0x516575 : 0x586c7a);
  box(scene, 0, 1.75, -4.5, 11, 0.15 + 3.5, 0.25, steel);
  box(scene, -5.5, 1.75, 0, 0.25, 3.65, 9, steel);
  for (let x = -5; x <= 5; x += 2) box(scene, x, 1.75, -4.32, 0.16, 3.6, 0.2, dark);
  for (let z = -3; z < 4; z += 2) {
    box(scene, -5.32, 2, z, 0.13, 2, 1.7, dark);
    box(scene, -5.24, 2, z, 0.08, 1.8, 1.52, 0x8edaf1);
    box(scene, -5.17, 2, z, 0.1, 0.075, 1.65, steel);
  }
  const board = new T.Group();
  scene.add(board);
  board.userData.action = point;
  targets.push(board);
  box(board, 0, 2.1, -4, 4.8, 2.55, 0.45, dark);
  box(board, 0, 3.26, -3.76, 4.75, 0.1, 0.06, mint);
  sign(board, 'OZMA / WORKSHOP', 0, 2.85, -3.52, 3.35);
  const readout = sign(board, 'TASK BOARD', 0, 2.05, -3.46, 3.7, '#173745', '#fff2bc');
  sign(board, 'POINT TO TASK', 0, 1.32, -3.45, 2.35);
  for (const x of [-3.5, 3.5]) {
    const accent = x < 0 ? gold : mint;
    for (const offset of [-1, 1]) box(scene, x + offset, 0.5, -2.6, 0.24, 1, 0.9, dark);
    box(scene, x, 1, -2.6, 2.8, 0.18, 1.3, wood);
    box(scene, x, 1.67, -2.96, 1.82, 1.17, 0.2, dark);
    for (let n = 0; n < 5; n++)
      box(
        scene,
        x - 0.28 + (n % 3) * 0.12,
        2.05 - 0.18 * n,
        -2.84,
        0.65 + (n % 3) * 0.24,
        0.055,
        0.04,
        n % 2 ? 0xabc1cc : accent,
      );
    box(scene, x, 1.13, -2.34, 1.3, 0.06, 0.36, steel);
    for (let n = 0; n < 4; n++) box(scene, x - 1 + n * 0.68, 0.01, 1.5, 0.46, 0.02, 0.07, accent);
    for (let n = 0; x > 0 && n < 2; n++) {
      box(scene, x * 1.21, 0.41 + n * 0.82, 2.9, 1, 0.8, 1, wood);
      box(scene, x * 1.21, 0.41 + n * 0.82, 2.9, 1.04, 0.18, 1.04, steel);
    }
  }
  function bot(x, z, accent, name, id) {
    const root = new T.Group();
    scene.add(root);
    root.position.set(x, 0, z);
    const body = new T.Group();
    root.add(body);
    for (const side of [-1, 1]) {
      box(root, side * 0.22, 0.17, 0, 0.33, 0.34, 0.48, dark);
      box(body, side * 0.51, 0.74, 0, 0.2, 0.52, 0.39, accent);
    }
    box(body, 0, 0.73, 0, 0.78, 0.83, 0.57, accent);
    box(body, 0, 0.81, 0.3, 0.36, 0.19, 0.06, dark);
    box(body, 0, 1.5, 0, 1.03, 0.72, 0.77, 0xe9e3cd);
    box(body, 0, 1.5, 0.39, 0.91, 0.45, 0.09, dark);
    for (const side of [-1, 1]) box(body, side * 0.2, 1.51, 0.445, 0.105, 0.19, 0.04, accent);
    box(body, 0, 1.91, 0, 0.13, 0.27, 0.13, steel);
    box(body, 0, 2.08, 0, 0.2, 0.18, 0.2, accent);
    sign(root, name, 0, 2.55, 0, 1.95);
    const ring = new T.Mesh(
      new T.RingGeometry(0.76, 0.83, 48),
      new T.MeshBasicMaterial({ color: accent, side: T.DoubleSide }),
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.025;
    root.add(ring);
    root.userData = { id, body, ring };
    if (id) {
      root.userData.action = () => talk(id);
      targets.push(root);
    }
    return root;
  }
  const pip = bot(-2.9, -0.5, gold, 'PIP / BUILD', 'build'),
    rue = bot(2.9, -0.5, mint, 'RUE / REVIEW', 'review');
  const player = bot(0, 2.7, 0x96aaff, 'YOU');
  const desk = new T.Group();
  scene.add(desk);
  desk.position.set(-3.08, 0, 2.9);
  desk.userData.action = openTerminal;
  targets.push(desk);
  box(desk, 0, 0.56, 0, 2.18, 1.12, 0.92, steel);
  box(desk, 0, 1.13, 0, 2.35, 0.15, 1.15, wood);
  box(desk, 0, 1.95, -0.13, 2.3, 1.38, 0.32, dark);
  box(desk, 0, 1.24, 0.3, 1.24, 0.08, 0.4, mint);
  const display = document.createElement('canvas');
  display.width = 1280;
  display.height = 720;
  const texture = new T.CanvasTexture(display);
  texture.colorSpace = T.SRGBColorSpace;
  const panel = new T.Mesh(
    new T.PlaneGeometry(2.12, 1.1925),
    new T.MeshBasicMaterial({ map: texture }),
  );
  panel.position.set(0, 1.95, 0.04);
  desk.add(panel);
  sign(desk, 'T / TERMINAL', 0, 3, 0, 2);
  function print(rows) {
    const c = display.getContext('2d');
    c.fillStyle = '#071e24';
    c.fillRect(0, 0, 1280, 720);
    c.fillStyle = '#74f3c6';
    c.font = 'bold 36px monospace';
    c.fillText('OZMA   /   WORKSHOP    •    SHARED SESSION', 35, 62);
    c.font = '29px monospace';
    rows
      .flatMap((line) => line.match(/.{1,67}/gu) || [''])
      .slice(-12)
      .forEach((line, n) => {
        c.fillStyle = n < 2 ? '#ffd47c' : '#c4eae2';
        c.fillText(line, 35, 125 + n * 42, 1210);
      });
    c.fillStyle = '#74f3c6';
    c.fillText(help, 35, 674, 1210);
    texture.needsUpdate = true;
  }
  let focused = false;
  const keys = new Set(),
    ray = new T.Raycaster(),
    mouse = new T.Vector2();
  const nearest = () =>
    [pip, rue, board]
      .map((obj) => [
        obj,
        obj === board
          ? player.position.distanceTo(new T.Vector3(0, 0, -3.5))
          : player.position.distanceTo(obj.position),
      ])
      .sort((a, b) => a[1] - b[1])[0];
  canvas.addEventListener('keydown', (e) => {
    if (e.key.toLowerCase() === 't') {
      openTerminal();
      return;
    }
    if (focused) return;
    const k = e.key.toLowerCase();
    if (!['a', 'w', 's', 'd', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright', 'e'].includes(k))
      return;
    e.preventDefault();
    keys.add(k);
    if (k === 'e' && !e.repeat) {
      const [target, d] = nearest();
      if (d < 2.5) target.userData.action();
    }
  });
  canvas.addEventListener('keyup', (e) => keys.delete(e.key.toLowerCase()));
  canvas.addEventListener('blur', () => keys.clear());
  canvas.addEventListener('pointerdown', (e) => {
    if (focused) {
      openTerminal();
      return;
    }
    canvas.focus({ preventScroll: true });
    const r = canvas.getBoundingClientRect();
    mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2);
    ray.setFromCamera(mouse, camera);
    let obj = ray.intersectObjects(targets, true)[0]?.object;
    while (obj && !obj.userData.action) obj = obj.parent;
    obj?.userData.action();
  });
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  let last = 0,
    width = 0,
    height = 0;
  function paint(now) {
    requestAnimationFrame(paint);
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    if (!w || !h) return;
    if (w !== width || h !== height) {
      width = w;
      height = h;
      renderer.setSize(w, h, false);
      const half = focused ? Math.max(0.9, (1.2 * h) / w) : Math.max(6.4, (7.75 * h) / w);
      Object.assign(camera, {
        left: (-half * w) / h,
        right: (half * w) / h,
        top: half,
        bottom: -half,
      });
      camera.updateProjectionMatrix();
    }
    const delta = Math.min(50, now - last) * 0.005;
    last = now;
    const down = (a, b) => Number(keys.has(a) || keys.has(b));
    const x = down('d', 'arrowright') - down('a', 'arrowleft'),
      z = down('s', 'arrowdown') - down('w', 'arrowup');
    if (x || z) {
      const next = player.position
        .clone()
        .addScaledVector(new T.Vector3(x, 0, z).normalize(), delta);
      next.x = T.MathUtils.clamp(next.x, -4.7, 4.7);
      next.z = T.MathUtils.clamp(next.z, Math.abs(next.x) > 1.4 ? -1.4 : -3, 3.95);
      if (
        !((next.x > 3.3 || next.x < -1.45) && next.z > 1.96) &&
        [pip, rue].every((b) => b.position.distanceTo(next) > 1.18)
      )
        player.position.copy(next);
      player.rotation.y = Math.atan2(x, z);
    }
    for (const bot of [pip, rue]) {
      bot.lookAt(player.position);
      bot.userData.body.position.y = motion.matches
        ? 0
        : 0.045 * Math.sin(now * 0.003 + bot.position.x);
    }
    renderer.render(scene, camera);
  }
  requestAnimationFrame(paint);
  canvas.focus({ preventScroll: true });
  return {
    print,
    focus(active) {
      focused = active;
      width = 0;
      keys.clear();
      if (active) {
        camera.position.set(-3.08, 1.91, 3.65);
        camera.lookAt(-3.08, 1.91, 2.94);
      } else {
        camera.position.set(6, 9, 14);
        camera.lookAt(0, 1, 0);
      }
    },
    update(s) {
      print(lines(s));
      for (const bot of [pip, rue]) bot.userData.ring.visible = bot.userData.id === s.agent;
      readout.setText(
        !s.online
          ? 'OFFLINE'
          : s.point?.revision !== s.revision && s.point
            ? 'STALE'
            : s.point?.label || `${s.tasks.length} TASKS`,
      );
    },
  };
}
