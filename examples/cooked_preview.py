# SPDX-License-Identifier: MIT
"""Offline wireframe preview. No renderer, game, source archive or network needed."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

from ozma_sdk import authored_world, cooked_view, world_view


def apply_view(snapshot, presentation, cut=None):
    """Apply an explicit view or named cut to a caller-supplied perspective baseline."""
    cooked_view.validate(snapshot, {'flat-mesh/v1', 'perspective/v1'})
    losses = ['camera.zoom', 'camera.panX', 'camera.panY', 'environment.background',
              'environment.light', 'environment.haze']
    if cut is not None:
        authored_world.validate(presentation, {'landmarks/v1', 'materials/v1', 'scenes/v1'})
        scenes = [s for s in presentation['scenes'] if s['name'] == cut]
        if not scenes:
            raise ValueError('unknown cut')
        presentation = scenes[0]['view']
        losses += ['landmarks', 'materials', 'other cuts', 'layout', 'comparison', 'depth']
    camera = world_view.validate(presentation, {'camera/v1', 'environment/v1'})['camera']
    result = dict(snapshot, camera=dict(snapshot['camera'], yaw=camera['yaw'], pitch=camera['pitch']))
    return result, {'dropped': losses, 'baseline': ['position', 'perspective', 'fov_y_deg', 'viewport']}


def load(folder):
    with (folder / 'scene.json').open('rb') as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError('manifest too long')
    scene = cooked_view.validate_json(raw.decode('utf8'), {'flat-mesh/v1', 'perspective/v1'})
    mesh = scene['mesh']
    path = folder / (mesh['sha256'] + '.bin')
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected regular mesh')
    size = 52 * mesh['triangles']
    with path.open('rb') as stream:
        data = stream.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != mesh['sha256']:
        raise ValueError('mesh length or digest mismatch')
    for row in struct.iter_unpack('<13f', data):
        if not (all(abs(x) <= 100000 for x in row[:9]) and
                all(0 <= x <= 1 for x in row[9:12]) and 0 <= row[12] <= 2):
            raise ValueError('mesh value outside profile')
    return scene, data


def project(camera, xyz):
    # Translate then rotate into eye space, independent of the GPU matrix.
    x, y, z = (a-b for a, b in zip(xyz, camera['position']))
    yaw, pitch = camera['yaw'], camera['pitch']
    x, z = x*math.cos(yaw)-z*math.sin(yaw), x*math.sin(yaw)+z*math.cos(yaw)
    y, z = y*math.cos(pitch)-z*math.sin(pitch), y*math.sin(pitch)+z*math.cos(pitch)
    half = math.tan(math.radians(camera['fov_y_deg']) / 2)
    return [x/half*camera['height']/camera['width'], y/half, (z-.05)*180/179.95, z]


def clip(poly):
    # Clip before division, including triangles that straddle the eye plane.
    for plane in ((1,0,0,1), (-1,0,0,1), (0,1,0,1), (0,-1,0,1), (0,0,1,0), (0,0,-1,1)):
        out = []
        for a, b in zip(poly[-1:] + poly[:-1], poly):
            da, db = (sum(p*q for p, q in zip(v, plane)) for v in (a, b))
            if (da < 0) != (db < 0):
                out.append([x+(y-x)*da/(da-db) for x, y in zip(a, b)])
            if db >= 0:
                out.append(b)
        poly = out
    return poly


def preview(folder, output):
    scene, data = load(folder)
    camera = scene['camera']
    w, h = camera['width'], camera['height']
    visible = 0
    with output.open('w') as svg:
        print(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" fill="none">', file=svg)
        print('<rect width="100%" height="100%" fill="#080c14"/>', file=svg)
        for row in struct.iter_unpack('<13f', data):
            points = [project(camera, row[i:i+3]) for i in (0, 3, 6)]
            print(json.dumps(points))
            polygon = clip(points)
            if len(polygon) >= 3:
                visible += 1
                coords = ' '.join(f'{(1+x/d)*w/2:.3f},{(1-y/d)*h/2:.3f}' for x,y,_,d in polygon)
                color = ''.join(f'{round(255*c**(1/2.2)):02x}' for c in row[9:12])
                print(f'<polygon stroke="#{color}" points="{coords}"/>', file=svg)
        print('</svg>', file=svg)
    return visible


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('svg', type=Path)
    args = parser.parse_args()
    preview(args.folder, args.svg)
