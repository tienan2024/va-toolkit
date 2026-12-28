import gzip
import json
import math
import tempfile
import unittest
from unittest.mock import patch
from dataclasses import replace
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from station_cad import bundled_library, check_models, load_library
from station_diagram import (PARTS, Diagram, DiagramError, aiming, load_diagram, make_part, optical_angle,
                             project, save_diagram, unproject)
from station_diagram_ui import StationDiagramPage, optical_target
from station_drawing_geometry import focus_rows, front_window, installation_marks, sheet_scale
from station_focus_lock import verify_focus
from station_mates import check_mates, mate_ports, move_assembly, nearest_mate, slider_values
from theme import STYLESHEETS


def sample_diagram():
    """Legacy drawing for compatibility tests."""
    return Diagram('线扫检测工位 · 布置示例', (
        make_part('material', '产品 / 料带'),
        make_part('roller', '进料滚筒', (-190, 0, -58)),
        make_part('roller', '出料滚筒'),
        make_part('mount', '相机支架', (155, 132, 100)),
        make_part('bar', '前侧条光', (-92, 0, 117), tilt=38),
        make_part('bar', '后侧条光', (92, 0, 117), tilt=38, yaw=180),
        make_part('camera', '线扫相机'),
    ))


class StationGeometryTests(unittest.TestCase):
    def test_focus_frame_and_sheet_scale(self):
        diagram = sample_diagram()
        box = (-.25, -.1, -.2, .1, .3, .1)
        front = front_window(diagram, [box], False)
        back = front_window(diagram, [box], True)
        self.assertAlmostEqual(front[0], -front[3])
        self.assertLess(front[0], box[0])
        self.assertEqual(back[0], front[3])
        self.assertEqual(front_window(diagram, [None], False), ())
        self.assertEqual(sheet_scale(.0584, .0584), 10)
        self.assertEqual(sheet_scale(.0584, .0584, True), 20)
        self.assertGreater(sheet_scale(.3, .26), 20)

    def test_out_of_plane_optical_dimensions_are_true_lengths(self):
        light = make_part('bar', origin=(5, 60, 100), yaw=90, tilt=45)
        diagram = Diagram('斜光', (light,))
        row, = focus_rows(diagram)
        self.assertAlmostEqual(row.distance, math.sqrt(2)*100)
        self.assertAlmostEqual(row.angle, 45)
        linear, angles, notes = installation_marks(diagram, {})
        self.assertFalse(linear or angles)
        self.assertIn('141.4 mm', notes[0][0])

    def test_original_cv1_retains_mounting_dimensions(self):
        lib = bundled_library()
        if not lib:
            self.skipTest('CV1 模型库未安装')
        self.assertFalse(focus_rows(lib.sample))
        marks, angles, notes = installation_marks(lib.sample, lib.models)
        sizes = [round(math.dist(m.first, m.second), 1) for m in marks if m.axis == 'aligned']
        self.assertEqual(sizes, [120., 120.])
        self.assertEqual((len(marks), len(angles)), (8, 2))
        self.assertEqual({n[2] for n in notes}, {'cable', 'hole'})

    def test_view_drag_preserves_hidden_coordinate_and_axis_hits_plane(self):
        part = make_part('camera', origin=(4, 12, 100), tilt=45, yaw=90)
        target, distance = aiming(part)
        self.assertAlmostEqual(target[0], 4)
        self.assertAlmostEqual(target[1], 112)
        self.assertAlmostEqual(target[2], 0)
        self.assertAlmostEqual(distance, 2**.5*100)
        self.assertEqual(unproject((9, -150), 'side', (4,12,100)), (9,12,150))
        for view in ('top','axon'):
            result = unproject(project((88,34,100),view),view,(4,12,100))
            for actual, expected in zip(result,(88,34,100)):
                self.assertAlmostEqual(actual,expected)
        self.assertIsNone(aiming(replace(part,tilt=90)))
        self.assertAlmostEqual(aiming(make_part('backlight'))[1],55)

    def test_project_validation_and_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'diagram.json'
            diagram = sample_diagram()
            save_diagram(path,diagram)
            self.assertEqual(load_diagram(path),diagram)
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertNotIn('model_id',data['parts'][0])
            data['parts'].append(data['parts'][0])
            path.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaises(DiagramError):
                load_diagram(path)

    def test_cad_reference_keeps_native_model_and_allows_an_upward_light(self):
        asset = {
            'schema': 'vt-station-models/1',
            'title': 'CAD Fixture',
            'models': [{'id': 'fixture.light', 'label': 'Light', 'source': 'Light.SLDPRT',
                        'kind': 'bar', 'size': [30, 200, 28], 'background': False,
                        'mesh': [{'color': '#c78b35', 'triangles': [[0,0,0,30,0,0,0,200,28]]}]}],
            'placements': [{'model': 'fixture.light', 'name': 'Bottom light',
                            'position': [0, 0, -50], 'tilt': 180}],
        }
        with tempfile.TemporaryDirectory() as folder:
            catalog_path = Path(folder) / 'catalog.gz'
            catalog_path.write_bytes(gzip.compress(json.dumps(asset).encode('utf-8')))
            library = load_library(catalog_path)
            path = Path(folder) / 'diagram.json'
            save_diagram(path, library.sample)
            diagram = load_diagram(path)
        check_models(diagram, library.models)
        self.assertEqual(diagram, library.sample)
        self.assertAlmostEqual(aiming(diagram.parts[0])[1], 50)
        with self.assertRaises(DiagramError):
            check_models(diagram, {})


class StationEditorTests(unittest.TestCase):
    def test_cv1_front_looks_from_aisle_and_picks_light_over_wall_bracket(self):
        library = bundled_library()
        if not library or 'cv1.machine' not in library.models:
            self.skipTest('CV1 模型库未安装')
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        self.addCleanup(page.close)
        page.views.setCurrentIndex(page.views.findData('side'))
        page.snap.setChecked(False)
        for visible in (False, True):
            page.reference_box.setChecked(visible)
            self.assertEqual(page.scene.view, 'aisle')
            for sign in (-1, 1):
                for x, kind in ((46, 'cv1.light'), (60, 'cv1.rod'), (74, 'cv1.light'), (95, 'cv1.bracket')):
                    pos = (sign*x, 37, 93.92)
                    screen = project(pos, page.scene.view)
                    self.assertEqual(screen, (-sign*x, -93.92))
                    self.assertEqual(page.pos_from_mouse(screen, (0, 37, 0)), pos)
                    self.assertEqual(page.scene.part_at(QPointF(*screen)).part.model_id, kind)
        self.assertEqual(page.diagram(), library.sample)
        with tempfile.TemporaryDirectory() as folder:
            page.export_png(Path(folder)/'front.png')
        page._set_diagram(sample_diagram())
        self.assertEqual(page.scene.view, 'side')
        page._set_diagram(library.sample)
        self.assertEqual(page.scene.view, 'aisle')

    def test_palette_lists_only_installed_cad_models(self):
        library = bundled_library()
        if not library:
            self.skipTest('CV1 模型库未安装')
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        self.addCleanup(page.close)
        self.assertEqual(page.sample_button.isHidden(), 'cv1.camera' not in library.models)
        page.palette_modes.setCurrentIndex(1)
        keys = []
        for index in range(page.stock_category.count()):
            page.stock_category.setCurrentIndex(index)
            grid = page.model_palette_scroll.widget().layout()
            keys.extend(grid.itemAt(i).widget().key for i in range(grid.count()))
        self.assertEqual(set(keys), set(dict(library.palette_models())))
        self.assertIsNone(page.add_part('camera'))
        self.assertEqual(page.add_part(keys[-1]).model_id, keys[-1])

    def test_original_line_lights_both_entries_add_native_pair(self):
        from station_cad import MOUNTED_LIGHTS, ORIGINAL_LIGHTS, library_at
        if not MOUNTED_LIGHTS.is_file():
            self.skipTest('未安装专用线光装配')
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            private_only = library_at(Path(folder))
        for library in (private_only, bundled_library()):
            with patch('station_diagram_ui.bundled_library', return_value=library):
                page = StationDiagramPage()
            self.addCleanup(page.close)
            page.palette_modes.setCurrentIndex(1)
            for category in ('特殊光源装配', '线光'):
                page.stock_category.setCurrentIndex(page.stock_category.findText(category))
                grid = page.model_palette_scroll.widget().layout()
                if category == '特殊光源装配':
                    self.assertEqual(grid.count(), 2)
                page._set_diagram(Diagram('空白'))
                for index, key in enumerate(ORIGINAL_LIGHTS):
                    card = grid.itemAt(index).widget()
                    self.assertEqual(card.key, key)
                    card.click()
                    self.assertFalse(page.active_item().model.reference_mount)
                    self.assertIn('clamp', page.active_item().model.ports)
                    self.assertNotIn(key.replace('extra.mounted.', 'extra.'), page.stock_groups[category])
                self.assertEqual(tuple(p.model_id for p in page.diagram().parts), ORIGINAL_LIGHTS)

    def test_no_placeholder_parts_without_library(self):
        app = QApplication.instance() or QApplication([])
        with patch('station_diagram_ui.bundled_library', return_value=None):
            page = StationDiagramPage()
        self.addCleanup(page.close)
        self.assertTrue(page.sample_button.isHidden())
        self.assertEqual(page.stock_category.count(), 0)
        page.palette_modes.setCurrentIndex(1)
        grid = page.model_palette_scroll.widget().layout()
        self.assertEqual(grid.count(), 1)
        self.assertIn('下载工位模型库', grid.itemAt(0).widget().text())
        for kind in PARTS:
            self.assertIsNone(page.add_part(kind))
        self.assertFalse(page.diagram().parts)
        self.assertFalse(page.has_unsaved_work())

    def test_every_station_tile_stays_visible_after_click_and_library_switch(self):
        app = QApplication.instance() or QApplication([])
        with patch('station_diagram_ui.bundled_library', return_value=None):
            page = StationDiagramPage()
        page._set_diagram(sample_diagram())
        self.addCleanup(page.close)
        page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        page.setStyleSheet(STYLESHEETS['classic'])
        page.resize(1370, 764)
        page.show()
        QTest.qWait(30)
        area = page.station_palette_scroll
        grid = page.station_palette
        height = area.viewport().height()
        self.assertGreaterEqual(grid.count(), 5)
        self.assertEqual(area.horizontalScrollBar().maximum(), 0)
        self.assertEqual(area.verticalScrollBar().maximum(), 0)
        for index in range(grid.count()):
            button = grid.itemAt(index).widget()
            self.assertTrue(button.isVisible())
            self.assertTrue(area.viewport().rect().contains(button.geometry()))
            self.assertFalse(button.icon().isNull())
            count = page.parts.count()
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            app.processEvents()
            self.assertEqual(page.parts.count(), count + 1)
            self.assertIs(grid.itemAt(index).widget(), button)
            self.assertEqual(area.viewport().height(), height)

        page.resize(1140, 566)
        app.processEvents()
        bar = area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        short_height = area.viewport().height()
        self.assertGreater(short_height, grid.itemAt(0).widget().height())
        QTest.mouseClick(grid.itemAt(grid.count() - 1).widget(), Qt.MouseButton.LeftButton)
        page.palette_modes.setCurrentIndex(1)
        app.processEvents()
        library = page.model_palette_scroll
        self.assertEqual(library.widget().layout().count(), 1)
        self.assertEqual(library.horizontalScrollBar().maximum(), 0)
        page.palette_modes.setCurrentIndex(0)
        app.processEvents()
        self.assertEqual(area.viewport().height(), short_height)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertEqual(area.horizontalScrollBar().maximum(), 0)

    def test_palette_handles_empty_long_names_and_replaced_source(self):
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        self.addCleanup(page.close)
        page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        page.resize(1200, 720)
        page.show()
        page._set_diagram(Diagram('新工位'))
        area = page.station_palette_scroll
        grid = page.station_palette
        QTest.qWait(20)
        self.assertGreater(area.height(), 30)
        self.assertIn('没有部件', grid.itemAt(0).widget().text())
        source = make_part('camera')
        page._set_diagram(Diagram('旧工位', (source,)))
        label = '工位一相机' * 7
        page.part_name.setText(label)
        page.rename_part()
        QTest.qWait(20)
        button = grid.itemAt(0).widget()
        self.assertIn(label, button.toolTip())
        self.assertEqual(area.horizontalScrollBar().maximum(), 0)
        duplicate = page.add_part(button.key)
        self.assertEqual(grid.count(), 1)
        page.parts.setCurrentRow(0)
        self.assertEqual(page.active_item().part.id, source.id)
        page.remove_part()
        app.processEvents()
        self.assertEqual(grid.itemAt(0).widget().key, 'placed:' + duplicate.id)
        single = area.height()
        page._set_diagram(Diagram('旧工位', (duplicate, make_part('bar'), make_part('mount'))))
        self.assertGreater(area.height(), single)
        page.remove_part()
        self.assertEqual(area.height(), single)

    def test_inline_edit_from_lower_bracket_locks_ray_and_preserves_mates(self):
        if not bundled_library():
            self.skipTest('CV1 模型库未安装')
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        page.resize(1450, 805)
        page.show()

        def edit(key, text, submit=Qt.Key.Key_Return):
            page.canvas.viewport().repaint()
            pos = page.scene.edit_regions[key][1].center().toPoint()
            QTest.mouseClick(page.canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
            self.assertTrue(page.canvas.input.isVisible())
            QTest.keyClicks(page.canvas.input, text)
            QTest.keyClick(page.canvas.input, submit)
            app.processEvents()

        try:
            page.views.setCurrentIndex(page.views.findData('side'))
            page.reference_box.setChecked(False)
            diagram = page.diagram()
            light = next(p for p in diagram.parts if p.kind == 'bar' and p.z < 0)
            parent = {mate.child: mate.parent for mate in diagram.mates}
            bracket = parent[parent[light.id]]
            page.parts.setCurrentRow(next(i for i, p in enumerate(diagram.parts) if p.id == bracket))
            app.processEvents()
            self.assertEqual(optical_target(page.scene), light)
            edit('degrees', '40', Qt.Key.Key_Escape)
            self.assertEqual(page.diagram(), diagram)
            edit('degrees', '60')
            after_angle = page.diagram()
            edit('distance', '135')
            updated = page.diagram()
            self.assertEqual(updated.focus_locked, (light.id,))
            verify_focus(updated)
            check_mates(updated, page.models)
            row, = focus_rows(updated)
            self.assertAlmostEqual(row.angle, 60, places=4)
            self.assertAlmostEqual(row.distance, 135, places=4)
            marks, _, _ = installation_marks(updated, page.models)
            self.assertIn(135., [round(math.dist(m.first, m.second), 1)
                                 for m in marks if m.axis == 'aligned'])
            edit('degrees', '100')
            self.assertEqual(page.diagram(), updated)
            page.undo_focus_alignment()
            self.assertEqual(page.diagram(), after_angle)
        finally:
            page.close()
            app.processEvents()

    def test_locked_focus_survives_angle_distance_target_and_reload(self):
        if not bundled_library():
            self.skipTest('CV1 模型库未安装')
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        page.show()
        app.processEvents()
        try:
            original = page.diagram()
            page.focus_all.click()
            self.assertEqual(len(page.focus_locked), 4)
            surface = page.scene.datum()
            verify_focus(page.diagram())
            for kind in ('camera', 'bar'):
                row = next(index for index, part in enumerate(original.parts) if part.kind == kind)
                page.parts.setCurrentRow(row)
                part = page.active_item().part
                initial_distance = aiming(part, surface)[1]
                page.optics_fields['degrees'].setValue(70)
                self.assertAlmostEqual(90-optical_angle(page.active_item().part, surface), 70, places=3)
                self.assertAlmostEqual(aiming(page.active_item().part, surface)[1], initial_distance, places=3)
                verify_focus(page.diagram())
                page.optics_fields['distance'].setValue(160)
                self.assertAlmostEqual(aiming(page.active_item().part, surface)[1], 160, places=3)
                self.assertAlmostEqual(90-optical_angle(page.active_item().part, surface), 70, places=3)
                verify_focus(page.diagram())
            page.set_focus_uv(31, -14, surface)
            self.assertEqual(page.diagram().focus.u, 31)
            verify_focus(page.diagram())
            self.assertEqual(page.diagram().mates, original.mates)
            check_mates(page.diagram(), page.models)
            before = page.diagram()
            page.optics_fields['distance'].setValue(100000)
            self.assertEqual(page.diagram(), before)
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/'focus.json'
                page.save_to(path)
                page._set_diagram(load_diagram(path), path)
                self.assertEqual(page.diagram(), before)
                page.focus_one.click()
                self.assertEqual(len(page.focus_locked), 3)
                verify_focus(page.diagram())
        finally:
            page.close()
            app.processEvents()

    def test_optical_inputs_edit_cv1_parts_without_breaking_mates(self):
        library = bundled_library()
        if not library:
            self.skipTest('CV1 模型库未安装')
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        page.resize(1180, 720)
        page.show()
        app.processEvents()

        def enter(key, text):
            field = page.optics_fields[key]
            self.assertTrue(field.isVisible() and field.isEnabled())
            QTest.mouseClick(field.lineEdit(), Qt.MouseButton.LeftButton)
            QTest.keyClick(field.lineEdit(), Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClicks(field.lineEdit(), text)
            QTest.keyClick(field.lineEdit(), Qt.Key.Key_Return)
            app.processEvents()

        try:
            originals = {part.id: part for part in page.diagram().parts}
            for kind in ('camera', 'bar'):
                row = next(index for index, part in enumerate(originals.values()) if part.kind == kind)
                item = page.parts.item(row)
                QTest.mouseClick(page.parts.viewport(), Qt.MouseButton.LeftButton,
                                 pos=page.parts.visualItemRect(item).center())
                self.assertEqual(page.active_item().part.kind, kind)
                surface = page.scene.datum()
                enter('degrees', '72.5')
                self.assertAlmostEqual(90-optical_angle(page.active_item().part, surface), 72.5, places=3)
                enter('distance', '150.25')
                edited = page.active_item().part
                self.assertAlmostEqual(aiming(edited, surface)[1], 150.25, places=3)
                self.assertAlmostEqual(90-optical_angle(edited, surface), 72.5, places=3)
                self.assertEqual(page.diagram().mates, library.sample.mates)
                check_mates(page.diagram(), page.models)
                before = page.diagram()
                enter('distance', '100000')
                self.assertEqual(page.diagram(), before)
                self.assertIn('超出', page.message.text())
                self.assertAlmostEqual(page.optics_fields['distance'].value(), 150.25)
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/'adjusted.json'
                page.save_to(path)
                self.assertEqual(load_diagram(path), page.diagram())
        finally:
            page.close()
            app.processEvents()

    def test_mouse_edit_and_png_preserve_entered_values(self):
        app = QApplication.instance() or QApplication([])
        page = StationDiagramPage()
        page.views.setCurrentIndex(page.views.findData('side'))
        page._set_diagram(sample_diagram())
        page.resize(1130,650)
        page.show()
        app.processEvents()
        try:
            camera = page.active_item()
            start = page.canvas.mapFromScene(camera.pos()+QPointF(0,-42))
            stop = page.canvas.mapFromScene(camera.pos()+QPointF(52,-72))
            QTest.mousePress(page.canvas.viewport(),Qt.MouseButton.LeftButton,pos=start)
            QTest.mouseMove(page.canvas.viewport(),stop,40)
            QTest.mouseRelease(page.canvas.viewport(),Qt.MouseButton.LeftButton,pos=stop)
            self.assertAlmostEqual(camera.part.x,52,delta=3)
            self.assertEqual(camera.part.y,0)
            self.assertAlmostEqual(camera.part.z,310,delta=3)
            page.fields['z'].setValue(321.25)
            page.views.setCurrentIndex(page.views.findData('top'))
            self.assertAlmostEqual(page.active_item().part.z,321.25)
            bar = next(part for part in page.diagram().parts if part.kind == 'bar')
            node = page.add_part('placed:' + bar.id, (94,68))
            self.assertEqual((node.x,node.y,node.z),(94,68,bar.z))
            self.assertTrue(page.has_unsaved_work())
            with tempfile.TemporaryDirectory() as folder:
                project_path = Path(folder)/'station.json'
                page.save_to(project_path)
                self.assertFalse(page.has_unsaved_work())
                self.assertEqual(load_diagram(project_path),page.diagram())
                for key in ('side','top','axon'):
                    page.views.setCurrentIndex(page.views.findData(key))
                    image_path = Path(folder)/(key+'.png')
                    page.export_png(image_path)
                    with Image.open(image_path) as image:
                        self.assertEqual(image.width,1660)
                        self.assertGreater(len(image.getcolors(100000)),15)
        finally:
            page.close()
            app.processEvents()


class StationMateTests(unittest.TestCase):
    def test_line_light_glass_datum_and_output_direction(self):
        import numpy as np
        from station_cad import ORIGINAL_LIGHTS
        lib = bundled_library()
        if not lib or not all(key in lib.models for key in ORIGINAL_LIGHTS):
            self.skipTest('未安装两套线光原装配')
        for part, length in zip(lib.original_lights().parts, (225, 450)):
            model = lib.models[part.model_id]
            vertices = np.concatenate([mesh for _, mesh in model.surfaces]).reshape(-1, 3)
            for x in (-11, 11):
                for y in (-length/2, length/2):
                    self.assertTrue(np.any(np.all(np.isclose(vertices, (x, y, -2.5), atol=.001), axis=1)))
            glass = vertices[np.abs(vertices[:, 2]) < .001]
            self.assertTrue(np.all(glass.min(0)[:2] <= (-11, -length/2)))
            self.assertTrue(np.all(glass.max(0)[:2] >= (11, length/2)))
            self.assertAlmostEqual(vertices[:, 2].min(), -2.5, places=3)
            self.assertEqual(model.ports['clamp'].point[::2], (-53, 52.25))
            self.assertEqual(aiming(part), ((part.x, part.y, 0), 135))
            hit, distance = aiming(replace(part, tilt=60))
            self.assertAlmostEqual(distance, 270)
            self.assertAlmostEqual(hit[0], part.x + 135*math.sqrt(3))

    def test_previous_line_light_clamp_keeps_shaft_travel_and_angle(self):
        from station_cad import ORIGINAL_LIGHTS, restore_light_mates
        from station_diagram import Mate
        lib = bundled_library()
        if not lib or not all(key in lib.models for key in (*ORIGINAL_LIGHTS, 'extra.rod-600')):
            self.skipTest('未安装线光和光杆')
        rod = lib.prototype('extra.rod-600')
        for key, z in zip(ORIGINAL_LIGHTS, (46.95, 47.45)):
            lamp = lib.prototype(key)
            model = lib.models[key]
            clamp = model.ports['clamp']
            old = replace(clamp, point=(53., clamp.point[1], z))
            legacy = {**lib.models, key: replace(model, ports={'clamp': old})}
            drawing = Diagram('旧图', (rod, lamp), (Mate(lamp.id, 'clamp', rod.id, 'axis'),))
            before = move_assembly(drawing, lamp, legacy, travel=310, twist=23)
            after = restore_light_mates(before, lib.models)
            check_mates(after, lib.models)
            self.assertIs(restore_light_mates(after, lib.models), after)
            travel, twist = slider_values(after.parts[1], rod, clamp, lib.models[rod.model_id].ports['axis'])
            self.assertAlmostEqual(travel, 310, places=3)
            self.assertAlmostEqual(twist, 23, places=3)

    def test_mounted_light_catalog_and_clamp_travel(self):
        from station_cad import BAR_PREFIX, MOUNT_PREFIX, ORIGINAL_LIGHTS
        from station_diagram import Mate
        from station_mates import compatible
        lib = bundled_library()
        if not lib or 'extra.rod-600' not in lib.models:
            self.skipTest('未安装工位模型库')
        palette = dict(lib.palette_models())
        bars = {k:m for k,m in palette.items() if k.startswith(BAR_PREFIX)}
        self.assertEqual(len(bars), 12)
        reference = lib.models['cv1.light']
        for key, model in bars.items():
            self.assertNotIn(key.replace('extra.cv1.', 'extra.'), palette)
            self.assertEqual(model.ports, reference.ports)
            self.assertTrue(any(mesh is reference.surfaces[1][1] for _,mesh in model.surfaces))
        self.assertFalse(palette['extra.sx-t50-500'].ports)
        for key, model in palette.items():
            if key.startswith(MOUNT_PREFIX):
                self.assertEqual(model.category, '特殊光源装配' if key in ORIGINAL_LIGHTS else '线光')
        special = {k:m for k,m in palette.items() if k.startswith(MOUNT_PREFIX)}
        rod = lib.prototype('extra.rod-600')
        for key, model in {**bars,**special}.items():
            lamp = lib.prototype(key)
            mate = Mate(lamp.id, 'clamp', rod.id, 'axis')
            d = Diagram('光源配合', (rod, lamp), (mate,))
            moved = move_assembly(d, lamp, lib.models, travel=350, twist=20)
            check_mates(moved, lib.models)
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'station.json'
                save_diagram(path, moved)
                self.assertEqual(load_diagram(path), moved)
        if not special:
            return
        small = lib.models['extra.rod-400'].ports['axis']
        short = special[MOUNT_PREFIX+'sx-s225-3d-ct']
        long = special[MOUNT_PREFIX+'sx-s450-3d-ct2']
        self.assertEqual((short.label, long.label), ('SX-S225-3D-CT', 'SX-S450-3D-CT2'))
        self.assertTrue(compatible(short.ports['clamp'], small))
        self.assertFalse(compatible(long.ports['clamp'], small))

    def test_attachment_chain_slides_rotates_follows_and_reopens(self):
        base = make_part('base', origin=(0, 0, -30))
        bracket = make_part('mount', origin=(20, 10, -2))
        rod = make_part('guide', origin=(20, 210, 172))
        camera = make_part('camera', origin=(20, 210, 71))
        diagram = Diagram('装配测试', (base, bracket, rod, camera))

        for child, parent in ((bracket, base), (rod, bracket), (camera, rod)):
            parts = {part.id: part for part in diagram.parts}
            match = nearest_mate(child, parts, diagram.mates, {})
            self.assertEqual(match.parent, parent.id)
            diagram = move_assembly(replace(diagram, mates=(*diagram.mates, match)), child, {})
        self.assertEqual(len(diagram.mates), 3)

        diagram = move_assembly(diagram, diagram.parts[-1], {}, travel=120, twist=30)
        camera_mate = diagram.mates[-1]
        plug, socket = mate_ports(camera_mate, {part.id: part for part in diagram.parts}, {})
        travel, twist = slider_values(diagram.parts[-1], diagram.parts[-2], plug, socket)
        self.assertAlmostEqual(travel, 120)
        self.assertAlmostEqual(twist, 30)

        diagram = move_assembly(diagram, replace(base, x=50, yaw=15, tilt=20, roll=7), {})
        check_mates(diagram, {})
        travel, twist = slider_values(diagram.parts[-1], diagram.parts[-2], plug, socket)
        self.assertAlmostEqual(travel, 120, places=5)
        self.assertAlmostEqual(twist, 30, places=5)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'chain.json'
            save_diagram(path, diagram)
            self.assertEqual(load_diagram(path), diagram)
