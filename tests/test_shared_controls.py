import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from PySide6.QtWidgets import (QApplication,QComboBox,QStyledItemDelegate,QListView,QLineEdit,QTableWidget,
    QScrollArea,QWidget,QVBoxLayout,QAbstractSpinBox)
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from toolbox import ToolboxWindow
from styled_controls import install_shared_controls


class SharedControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_wheel_scrolls_page_or_open_list_without_switching_combo_value(self):
        page = QScrollArea()
        page.resize(320, 240)
        content = QWidget()
        content.setMinimumHeight(800)
        layout = QVBoxLayout(content)
        combo = QComboBox()
        combo.addItems([str(i) for i in range(25)])
        layout.addWidget(combo)
        layout.addStretch()
        page.setWidgetResizable(True)
        page.setWidget(content)
        install_shared_controls(page)
        page.show()
        self.app.processEvents()
        try:
            page_scroll = page.verticalScrollBar()
            delta = QPoint(0, -120)
            for editable in (False, True):
                combo.setEditable(editable)
                combo.setCurrentIndex(3)
                for focus in (False, True):
                    (combo if focus else page).setFocus()
                    page_scroll.setValue(0)
                    position = combo.mapTo(page, combo.rect().center())
                    QTest.wheelEvent(page.windowHandle(), position, delta)
                    self.assertEqual(combo.currentIndex(), 3)
                    self.assertGreater(page_scroll.value(), 0)

            page_scroll.setValue(0)
            combo.setEditable(False)
            QTest.keyClick(combo, Qt.Key.Key_Down)
            self.assertEqual(combo.currentIndex(), 4)
            combo.showPopup()
            self.app.processEvents()
            view = combo.view()
            list_scroll = view.verticalScrollBar()
            list_scroll.setValue(0)
            popup = view.window()
            position = view.viewport().mapTo(popup, view.viewport().rect().center())
            QTest.wheelEvent(popup.windowHandle(), position, delta)
            self.assertGreater(list_scroll.value(), 0)
            self.assertEqual(page_scroll.value(), 0)
            self.assertEqual(combo.currentIndex(), 4)
        finally:
            page.close()
            self.app.processEvents()

    def test_all_pages_use_shared_popup_without_changing_item_data(self):
        window=ToolboxWindow();window.show()
        try:
            for page in range(4):
                window.select_page(page);self.app.processEvents()
                combos=window.pages.widget(page).findChildren(QComboBox)
                self.assertTrue(combos)
                combo=next(c for c in combos if c.isVisible() and c.isEnabled())
                before=[combo.itemData(i) for i in range(combo.count())]
                combo.showPopup();self.app.processEvents();self.assertTrue(combo.view().isVisible())
                self.assertGreaterEqual(combo.view().sizeHintForRow(0),32)
                combo.hidePopup();self.assertEqual(before,[combo.itemData(i) for i in range(combo.count())])
                self.assertTrue(combo.property('vtSharedReady'))
            ref=window.defect.reference;auto=window.defect.auto_reference
            auto.setChecked(True);self.assertFalse(ref.isEnabled());auto.setChecked(False);self.assertTrue(ref.isEnabled())
        finally:window.close();self.app.processEvents()

    def test_number_boxes_without_arrows_keep_room_for_their_value_on_all_pages(self):
        # Qt 6.11.3 and 6.12.0 shrink this text area to 1 px under the toolbox style sheet, so the values look blank.
        window=ToolboxWindow();window.show();checked=0
        try:
            for page in range(4):
                window.select_page(page);self.app.processEvents()
                # The default material tab hides the synthesis spin boxes.
                tabs = window.defect.controls if page == 1 else None
                visited = set()
                for tab in range(tabs.count() if tabs is not None else 1):
                    if tabs is not None:
                        tabs.setCurrentIndex(tab)
                        self.app.processEvents()
                    for spin in window.pages.widget(page).findChildren(QAbstractSpinBox):
                        if spin in visited or not spin.isVisible() or spin.buttonSymbols()!=QAbstractSpinBox.ButtonSymbols.NoButtons:continue
                        visited.add(spin)
                        checked+=1;edit=spin.lineEdit().geometry()
                        self.assertGreater(edit.width()*2,spin.width(),f'page {page}, tab {tab} {spin.text()!r}: text area {edit.getRect()}')
            self.assertGreaterEqual(checked,10)
        finally:window.close();self.app.processEvents()

    def test_dynamic_editable_combo_keeps_custom_view_and_delegate(self):
        window=ToolboxWindow();window.show();window.select_page(2);self.app.processEvents()
        try:
            dynamic=QComboBox(window.script);view=QListView();delegate=QStyledItemDelegate(view)
            view.setItemDelegate(delegate);dynamic.setView(view);dynamic.setEditable(True)
            dynamic.addItem('规则A',17);dynamic.addItem('规则B',23);dynamic.show();self.app.processEvents();self.app.processEvents()
            self.assertIs(dynamic.view(),view);self.assertIs(view.itemDelegate(),delegate)
            self.assertEqual(dynamic.itemData(1),23);dynamic.setEditText('自定义值');self.assertEqual(dynamic.currentText(),'自定义值')
            dynamic.lineEdit().setReadOnly(True);QTest.keyClicks(dynamic.lineEdit(),'ignored');self.assertEqual(dynamic.currentText(),'自定义值')
            self.assertTrue(dynamic.property('vtSharedReady'))
        finally:window.close();self.app.processEvents()

    def test_application_style_change_after_closing_toolbox(self):
        window=ToolboxWindow();window.show();self.app.processEvents();window.close()
        self.app.setStyle('Fusion');self.app.processEvents()
        next_window=ToolboxWindow();next_window.show();next_window.select_page(3);self.app.processEvents()
        try:
            combo=next_window.camera.controls['kind'];combo.showPopup();self.app.processEvents()
            self.assertTrue(combo.view().isVisible());combo.hidePopup()
        finally:next_window.close();self.app.processEvents()

    def test_compact_table_popup_rows_match_paint_and_mouse_selection(self):
        window=ToolboxWindow();window.show();window.select_page(3)
        try:
            combo=window.camera.controls['optics_method']
            original=[combo.itemData(i) for i in range(combo.count())]
            for _ in range(3):
                combo.showPopup()
                for _ in range(4):self.app.processEvents()
                view=combo.view();rects=[view.visualRect(combo.model().index(i,0)) for i in range(combo.count())]
                self.assertGreaterEqual(rects[1].top(),rects[0].bottom()+1)
                self.assertGreaterEqual(rects[0].height(),32)
                self.assertEqual(view.indexAt(rects[1].center()).row(),1)
                self.assertLess(rects[-1].bottom(),view.viewport().height())
                self.assertEqual(view.verticalScrollBar().maximum(),0)
                QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=rects[1].center());self.app.processEvents()
                self.assertEqual(combo.currentData(),'thin_lens')
            self.assertEqual(original,[combo.itemData(i) for i in range(combo.count())])
        finally:window.close();self.app.processEvents()


if __name__=='__main__':unittest.main()
