# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[3]


def raster_point(quad, u, v):
    """Forward planar homography for a unit-square source, y increasing down."""
    for i, (x, y) in enumerate(quad):
        bx, by = quad[(i+1) % 4]
        cx, cy = quad[(i+2) % 4]
        if not (0 <= x <= 1 and 0 <= y <= 1 and (bx-x)*(cy-y) > (by-y)*(cx-x)):
            raise ValueError('unreachable or non-convex raster quad')
    (x0,y0), (x1,y1), (x2,y2), (x3,y3) = quad
    a,b,c,d = x1-x2, x3-x2, y1-y2, y3-y2
    ex,ey = x0-x1+x2-x3, y0-y1+y2-y3
    g,h = (ex*d-b*ey)/(a*d-b*c), (a*ey-ex*c)/(a*d-b*c)
    w = 1 + g*u + h*v
    return ((x0+(x1*(1+g)-x0)*u+(x3*(1+h)-x0)*v)/w,
            (y0+(y1*(1+g)-y0)*u+(y3*(1+h)-y0)*v)/w)


class Prewarp(unittest.TestCase):
    def test_calibration_requires_matching_native_state(self):
        examples = ROOT / 'examples/device-characterization'
        for filename, state, center_y in [
                ('projector-prewarp-none.json', 'none', 2/3),
                ('projector-prewarp.json', 'vertical-max/setting-4', 3/7)]:
            claim = json.loads((examples / filename).read_text())['claims'][0]
            conditions = claim['conditions']
            setup = {key: value for key, value in conditions.items() if key != 'nativeCorrection'}

            def select(context, content_aspect):
                target = claim['value'].get('targetAspect')
                if not target or target[0]*content_aspect[1] != target[1]*content_aspect[0]:
                    return None
                if all(context.get(key) == value for key, value in conditions.items()):
                    return claim['value']['rasterQuad']

            with self.subTest(state=state):
                matched = setup | {'nativeCorrection': state}
                quad = select(matched, (1920, 1080))
                self.assertIsNone(select(matched, (4, 3)))
                self.assertAlmostEqual(raster_point(quad, .5, .5)[1], center_y)
                self.assertIsNone(select(setup, (16, 9)))
                for other in {'none', 'off', 'vertical-max/setting-3', 'vertical-max/setting-4'} - {state}:
                    self.assertIsNone(select(setup | {'nativeCorrection': other}, (16, 9)))
                del claim['value']['targetAspect']
                self.assertIsNone(select(matched, (16, 9)))

    def test_residual_in_raster_space(self):
        record = json.loads((ROOT/'examples/device-characterization/projector-prewarp.json').read_text())
        quad = record['claims'][0]['value']['rasterQuad']
        for source, expected in zip([(0,0),(1,0),(1,1),(0,1)], quad):
            self.assertEqual(raster_point(quad, *source), tuple(expected))
        # Interior point differentiates projective mapping from bilinear interpolation.
        self.assertAlmostEqual(raster_point(quad, .5, .5)[1], 3/7)
        for invalid in [quad[::-1], [quad[0],quad[2],quad[1],quad[3]], [[-0.1,0],*quad[1:]]]:
            with self.assertRaises(ValueError):
                raster_point(invalid, .5, .5)
