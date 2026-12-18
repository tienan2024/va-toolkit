"""Geometric invariants for installation drawings. No SW installation needed for these tests."""
from dataclasses import replace
import math
import unittest

import numpy as np
from PySide6.QtWidgets import QApplication

from station_diagram import Diagram, FocusTarget, Mate, make_part, sample_diagram
from station_installation import Bounds, FAR, NEAR, installation_plan, drilling_rings


def bracket(x=0., z=0., y=-245., tilt=0.):
    return replace(make_part('mount', origin=(x, y, z), tilt=tilt), model_id='cv1.bracket')


class InstallationTests(unittest.TestCase):
    def test_no_separate_hole_sheet(self):
        from station_diagram_ui import StationDiagramPage
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        try:
            self.assertFalse(any('孔位' in a.text() for a in page.export_button.menu().actions()))
        finally:
            page.close()
            app.processEvents()

    def test_centerline_uses_rod_axis_and_projected_origin(self):
        # 135 mm at 60 degrees describes the light, not the guide or the slot.
        light = make_part('bar', origin=(-67.5, 0., -135*math.sin(math.pi/3)), tilt=150)
        base = bracket(-95.9, -166.1036724)
        d = Diagram('测试', (light, base), (Mate(light.id, '', base.id, ''),))
        plan = installation_plan(d)
        r, m = plan.rays[0], plan.mounts[0]
        self.assertEqual((NEAR, FAR), (53, 103))
        self.assertAlmostEqual(r.degrees, 60.)
        self.assertAlmostEqual(r.distance, 135.)
        self.assertEqual(r.base, 'S1')
        self.assertAlmostEqual(math.hypot(*m.xz(plan.focus)), 191.8, places=4)
        np.testing.assert_allclose(m.xz(plan.focus, NEAR), (-148.9, -166.1036724))
        np.testing.assert_allclose(m.xz(plan.focus, FAR), (-198.9, -166.1036724))
        moved = installation_plan(replace(d, focus=FocusTarget(None, 18., 30.)))
        self.assertAlmostEqual(moved.mounts[0].xz(moved.focus, NEAR)[0], -166.9)
        self.assertEqual(moved.mounts[0].pivot, m.pivot)

    def test_rotated_and_combined_mount(self):
        base = replace(bracket(20., 30., -45., 180.), model_id='cv1.short-rail')
        m = installation_plan(Diagram('测试', (base,))).mounts[0]
        np.testing.assert_allclose(m.pivot, (20., -245., 30.))
        np.testing.assert_allclose(m.at(FAR), (123., -245., 30.))
        other = replace(base, tilt=37.)
        m = installation_plan(Diagram('测试', (other,))).mounts[0]
        self.assertAlmostEqual(math.dist(m.at(NEAR), m.at(FAR)), 50.)
        self.assertAlmostEqual(math.dist(m.pivot, m.at(FAR)), 103.)

    def test_overlap_is_not_collision_and_depth_matters(self):
        left = bracket()
        right = bracket(145, tilt=180.)
        plan = installation_plan(Diagram('测试', (left, right)))
        self.assertEqual(plan.mounts[0].overlap, ('S2',))
        self.assertFalse(any(m.conflicts for m in plan.mounts))
        inward = replace(right, tilt=0.)
        m = installation_plan(Diagram('测试', (left, inward))).mounts[0]
        self.assertTrue(m.blocked[0])
        self.assertFalse(m.blocked[180])
        colliding = installation_plan(Diagram('测试', (replace(left, tilt=180.), inward)))
        self.assertEqual(colliding.mounts[0].conflicts, ('S2',))
        separate = installation_plan(Diagram('测试', (left, replace(inward, y=-86.))))
        self.assertFalse(separate.mounts[0].overlap)
        self.assertFalse(any(separate.mounts[0].blocked))

    def test_wall_table_and_unknown_geometry(self):
        wall = replace(bracket(0, 0), model_id='cv1.machine')
        base = bracket(-440., 70.)
        mate = Mate(base.id, 'foot', wall.id, 'wall')
        m = installation_plan(Diagram('测试', (wall, base), (mate,))).mounts[0]
        self.assertIn('墙边', m.conflicts)
        self.assertTrue(m.blocked[270])
        self.assertFalse(m.blocked[0])
        for b in (replace(base, cad_file='custom.SLDPRT'), replace(base, yaw=33), make_part('base')):
            p = installation_plan(Diagram('测试', (b,)))
            self.assertFalse(p.mounts)
            self.assertTrue(p.unknown)

    def test_clearance_added_only_above_camera(self):
        camera, support = make_part('camera'), make_part('mount')
        d = Diagram('测试', (camera, support, make_part('roller'), make_part('material')))
        boxes = {camera.id: Bounds((-20, -2, 100), (21, 15, 180.1)),
                 support.id: Bounds((-100, -4, -5), (20, 100, 205))}
        self.assertEqual(installation_plan(d, native_bounds=boxes).space.required, (121, 104, 236))
        boxes[support.id] = Bounds((-100, -4, -5), (20, 100, 250))
        self.assertEqual(installation_plan(d, native_bounds=boxes).space.required, (121, 104, 255))

    def test_drawing_rings_only_on_known_parallel_bases(self):
        parts = (bracket(42., 10.), replace(bracket(), yaw=30.),
                 replace(bracket(), cad_file='other.SLDPRT'), make_part('base'))
        self.assertEqual(list(drilling_rings(Diagram('工位', parts))),
                         [((42., -245., 10.), 53., 103.)])

    def test_stock_models_can_be_placed_and_reopened(self):
        from station_cad import bundled_library, check_models
        from station_diagram import save_diagram, load_diagram
        from tempfile import TemporaryDirectory
        from pathlib import Path
        lib = bundled_library()
        if not lib or 'extra.rod-600' not in lib.models:
            self.skipTest('No private stock catalog')
        stock = [lib.prototype(k) for k, m in lib.models.items() if m.category]
        self.assertEqual({p.width for p in stock if p.kind == 'guide'}, {400, 600, 800, 1000})
        self.assertEqual(len([p for p in stock if p.kind == 'camera']), 3)
        for p in stock:
            if p.kind == 'guide':
                self.assertEqual(lib.models[p.model_id].ports['axis'].limits, (73, p.width))
        with TemporaryDirectory() as folder:
            path = Path(folder)/'test.json'
            save_diagram(path, Diagram('工位', tuple(stock)))
            check_models(load_diagram(path), lib.models)
