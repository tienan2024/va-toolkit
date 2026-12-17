"""Geometric invariants for previews. No SW installation needed for these tests."""
from dataclasses import replace
import math
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from station_diagram import Diagram, FocusTarget, Mate, make_part, sample_diagram
from station_export import _bitmap_projection
from station_installation import Bounds, FAR, NEAR, installation_plan
from station_preview import _angle, export_sheets


def bracket(x=0., z=0., y=-245., tilt=0.):
    return replace(make_part('mount', origin=(x, y, z), tilt=tilt), model_id='cv1.bracket')


class InstallationTests(unittest.TestCase):
    def test_canvas_menu_exports_without_solidworks(self):
        from station_diagram_ui import StationDiagramPage
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        try:
            if not page.model_library:
                self.skipTest('本机未安装 CV1 库')
            page._set_diagram(page.model_library.sample)
            action = next(a for a in page.export_button.menu().actions() if '孔位' in a.text())
            with tempfile.TemporaryDirectory() as temp:
                target = Path(temp)/'安装确认.png'
                with patch('station_diagram_ui.QFileDialog.getSaveFileName', return_value=(str(target), '')):
                    action.trigger()
                self.assertTrue(target.exists())
                self.assertIsNone(page.export_worker)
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
        self.assertEqual(_angle(m), 0.)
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

    def test_native_projection_matches_aisle_direction_and_crop(self):
        matrix = _bitmap_projection([-1,0,0,0,-1,0,0,0,1,1015,581.785714,0,1292.85714,0,0,0],
                                    (9,196,2039,1101))
        np.testing.assert_allclose(np.array([195,0,0,1]) @ matrix, (657., 977.), atol=1.)

    def test_renderer_with_and_without_known_slot(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = QImage(2160, 1520, QImage.Format.Format_RGB32)
            image.fill(0xffdddddd)
            raw = root/'raw.png'
            self.assertTrue(image.save(str(raw)))
            for title, d in [('已知', Diagram('测试', (bracket(), make_part('camera')))),
                             ('未知', sample_diagram())]:
                plan = installation_plan(d)
                transform = np.array([[1., 0.], [0., 0.], [0., -1.], [1080., 760.]])
                export_sheets(plan, root, title, raw, transform, raw, None, True)
                self.assertEqual((root/f'{title}_底座孔位图.png').exists(), title == '已知')
                for f in root.glob(f'{title}_*.png'):
                    sheet = QImage(str(f))
                    self.assertEqual((sheet.width(), sheet.height()), (2160, 1520))
                    self.assertNotEqual(sheet.pixel(100, 10), image.pixel(100, 10))
        app.processEvents()
