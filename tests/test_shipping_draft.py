from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication

from shipping import Material, ON_SITE, export_device_shipping, read_draft, write_draft
from shipping_ui import ShippingPage


class ShippingDraftTests(unittest.TestCase):
    def test_draft_restores_positions_and_station_assignment(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            page = ShippingPage(autosave=False)
            try:
                page.project_name.setText('测试草稿')
                page.add_pair(initial=True)
                page.pairs[1].set_identity(5, '备用工控机')
                page.update_station_hosts()
                station = page.stations[0]
                station.host_choice.setCurrentIndex(station.host_choice.findData(5))
                station.table.item(0, 1).setText('未填写完的项目')
                station.setPos(-45, 900)
                path = Path(folder) / 'draft.json'
                draft = page.draft_document()
                write_draft(path, draft)
                page.restore_draft(read_draft(path))
                self.assertEqual(page.draft_document(), draft)
                self.assertFalse(page.unsaved_on_close())
                page.stations[0].moveBy(10, 0)
                self.assertTrue(page.unsaved_on_close())
            finally:
                page.close()
                app.processEvents()

    def test_export_keeps_on_site_in_detail_and_combines_shipments(self):
        def part(model, amount):
            return Material('相机', model, '台', None, Decimal(amount), '')

        with tempfile.TemporaryDirectory() as folder:
            path = export_device_shipping(folder, '测试清单', '',
                [('工位 1', [part(ON_SITE, 0), part('A', 1)]), ('工位 2', [part('A', 2), part('B', 0)])])
            book = load_workbook(path, read_only=True)
            try:
                detail = list(book['发货明细'].values)
                stock = [row for row in book['备料汇总'].values if '相机' in row]
                self.assertTrue(any(ON_SITE in row and 0 in row for row in detail))
                self.assertEqual(len(stock), 1)
                self.assertIn('A', stock[0])
                self.assertIn(3, stock[0])
            finally:
                book.close()
