"""Equipment and cable canvas for the shipping list."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import re

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, QSizeF, QSignalBlocker, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QGraphicsItem, QGraphicsPathItem, QGraphicsProxyWidget, QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem,
    QGridLayout,
    QGraphicsView, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QSpinBox, QStyledItemDelegate, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from shipping import (DRAFT_SCHEMA, ON_SITE, Material, ShippingError, ShippingLibrary, default_draft_path, export_device_shipping,
                      quantity, quantity_text, read_draft, shipping_defaults, write_draft)
from styled_controls import style_control
from theme import STYLESHEETS, widget_theme
from ui_controls import unattended


WIRE_COLORS = {
    '相机网线': '#2873ab', '相机电源线': '#a85823', '光源线': '#8255a1', 'PLC 通讯线': '#25806a',
}
LIGHT_NAMES = {'光源', '光源（光源+底座）'}
LIGHT_CABLE_NAMES = {'光源延长线', '光源线'}
CABINET_TYPES = ('单屏机柜', '六联屏机柜', '柜体', '机柜')
PAIRED_NAMES = {'工控机', '显示器', '高清线', '数据线', '显示器数据线', '工控机电源线', '显示器电源线',
                '工控机电源适配器', '显示器电源适配器', '工控机电源延长线', '显示器电源延长线', '采集卡'}
CABINET_NAMES = PAIRED_NAMES | {'显卡', '键鼠', '鼠标垫', '加密狗'}
INCLUDED = '随设备配套'
UNSPECIFIED_MODELS = {'', '(无型号)', '（无型号）'}
STATION_REQUIRED = tuple((name, {name}) for name in ('相机', '镜头', '相机网线', '相机电源线'))
CABINET_SINGLE_WIDTH = 570
CABINET_DOUBLE_WIDTH = 1118
STATION_COLUMN_GAP = 106
MIN_ZOOM, MAX_ZOOM = .30, 1.65
# Below this the card text gets too small to edit; the first view and auto layout stop here and scroll instead.
READABLE_ZOOM = .85
NAME_LIMIT = 60


def material(name, model='', unit='', count=0, remark=''):
    return Material(name, model, unit, None, Decimal(0 if model == ON_SITE else count), remark)


def button(layout, title, callback):
    widget = QPushButton(title)
    widget.clicked.connect(callback)
    layout.addWidget(widget)
    return widget


def dark_palette(widget):
    return widget.palette().color(QPalette.ColorRole.Window).lightness() < 120


class CanvasCombo(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


def model_options(choices):
    return list(dict.fromkeys([*(choice for choice in choices if choice not in UNSPECIFIED_MODELS), ON_SITE]))


def catalog_combo(choices, label, value='', placeholder='选型号或手填'):
    combo = CanvasCombo()
    combo.setEditable(True)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(6)
    combo.setAccessibleName(label)
    combo.setToolTip(label)
    combo.addItems(model_options(choices))
    combo.setEditText(value)
    combo.lineEdit().setPlaceholderText(placeholder)
    style_control(combo)
    return combo


class MaterialDialog(QDialog):
    def __init__(self, parent, catalog, *, initial=None, catalog_only=False):
        super().__init__(parent)
        self.catalog = catalog
        self.catalog_only = catalog_only
        self.editing = initial is not None
        self.setWindowTitle('编辑配件' if self.editing else '新增配件类型或型号' if catalog_only else '添加配件')
        self.setMinimumWidth(480)
        form = QFormLayout(self)
        form.setContentsMargins(18, 18, 18, 18)
        self.name = CanvasCombo()
        self.name.setEditable(True)
        self.name.addItem('')
        self.name.addItems(sorted(catalog))
        self.name.lineEdit().setPlaceholderText('搜索配件名称，或输入新配件')
        self.model = CanvasCombo()
        self.model.setEditable(True)
        for combo in (self.name, self.model):
            style_control(combo)
        self.unit = QLineEdit()
        self.amount = QLineEdit('1')
        self.remark = QLineEdit()
        fields = [('配件类型 / 名称', self.name), ('型号 / 规格', self.model), ('单位', self.unit)]
        if not catalog_only:
            fields.extend((('发货数量', self.amount), ('备注', self.remark)))
        for label, field in fields:
            form.addRow(label, field)
        self.error = QLabel()
        self.error.setObjectName('Message')
        self.error.setProperty('error', True)
        self.error.setWordWrap(True)
        self.error.hide()
        form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('保存' if catalog_only or self.editing else '加入节点')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept_material)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.name.currentTextChanged.connect(self.load_models)
        self.model.currentTextChanged.connect(self.load_unit)
        if initial is not None:
            name, model, amount, unit, remark = initial
            self.name.setEditText(name)
            self.model.setEditText(model)
            self.unit.setText(unit)
            self.amount.setText(amount)
            self.remark.setText(remark)

    def load_models(self, name):
        with QSignalBlocker(self.model):
            self.model.clear()
            models = list(self.catalog.get(name.strip(), {}))
            self.model.addItems(models if self.catalog_only else model_options(models))
            self.model.setEditText(models[0] if models else '')
        self.load_unit(self.model.currentText())

    def load_unit(self, model):
        if not self.catalog_only:
            existing = model == ON_SITE
            if existing and self.amount.isEnabled():
                self._previous_amount = self.amount.text()
                self.amount.setText('0')
            elif not existing and not self.amount.isEnabled():
                self.amount.setText(getattr(self, '_previous_amount', '1') or '1')
            self.amount.setEnabled(not existing)
            if existing:
                return
        units = self.catalog.get(self.name.currentText().strip(), {}).get(model, ())
        self.unit.setText(next((unit for unit in units if unit and unit != '请核对字典'), ''))

    def accept_material(self):
        name, model = self.name.currentText().strip(), self.model.currentText().strip()
        unit = self.unit.text().strip()
        try:
            count = quantity(self.amount.text())
            if not name or not unit or unit == '请核对字典':
                raise ShippingError('请填写配件名称和单位。')
            if self.catalog_only and ON_SITE in (name, model):
                raise ShippingError('请选择实际配件名称和型号。')
            if not count and not self.editing and model != ON_SITE:
                raise ShippingError('发货数量应大于 0。')
        except ShippingError as error:
            self.error.setText(str(error))
            self.error.show()
            return
        self.material = material(name, model, unit, count, self.remark.text().strip())
        self.accept()


class CatalogDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setWindowTitle('配件库')
        self.resize(650, 420)
        layout = QVBoxLayout(self)
        label = QLabel('自定义配件可在机柜和工位中选用。')
        label.setObjectName('Subtle')
        layout.addWidget(label)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName('ScriptTable')
        self.table.setHorizontalHeaderLabels(('配件类型 / 名称', '型号 / 规格', '单位'))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.itemDoubleClicked.connect(lambda _: self.edit_row())
        self.table.itemSelectionChanged.connect(self.update_actions)
        layout.addWidget(self.table)
        tools = QHBoxLayout()
        button(tools, '新增类型或型号', lambda: self.edit_row(add=True))
        self.edit = button(tools, '编辑', self.edit_row)
        self.delete = button(tools, '删除', self.remove_row)
        tools.addStretch()
        button(tools, '关闭', self.accept)
        layout.addLayout(tools)
        self.refresh_rows()

    def update_actions(self):
        selected = bool(self.table.selectedItems())
        self.edit.setEnabled(selected)
        self.delete.setEnabled(selected)

    def refresh_rows(self):
        rows = self.page.library.catalog
        self.table.clearContents()
        self.table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(value))
        self.table.clearSelection()
        self.update_actions()

    def edit_row(self, checked=False, *, add=False):
        row = -1 if add else self.table.currentRow()
        rows = list(self.page.library.catalog)
        if not add and not 0 <= row < len(rows):
            return
        initial = (rows[row][0], rows[row][1], '1', rows[row][2], '') if row >= 0 else None
        dialog = MaterialDialog(self, self.page.catalog, initial=initial, catalog_only=True)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        record = list(dialog.material.key)
        if any(value == record for index, value in enumerate(rows) if index != row):
            QMessageBox.information(self, '配件库', '该配件、型号和单位已在配件库中。')
            return
        if row < 0:
            rows.append(record)
        else:
            rows[row] = record
        self.save_rows(rows)

    def remove_row(self):
        rows = list(self.page.library.catalog)
        if self.table.selectedItems():
            row = self.table.currentRow()
            name, model, _ = rows[row]
            if QMessageBox.question(self, '删除配件', f'从自定义配件库删除 {name} {model}？') == QMessageBox.StandardButton.Yes:
                rows.pop(row)
                self.save_rows(rows)

    def save_rows(self, rows):
        try:
            self.page.library.save(catalog=rows)
        except (OSError, ShippingError) as error:
            QMessageBox.warning(self, '保存配件库失败', str(error))
            return
        self.page.reload_catalog()
        self.refresh_rows()


class PartModelDelegate(QStyledItemDelegate):
    def __init__(self, table, page):
        super().__init__(table)
        self.page = page

    def createEditor(self, parent, option, index):
        name = index.siblingAtColumn(0).data()
        field = catalog_combo(self.page.catalog.get(name, ()), '配件型号')
        field.setParent(parent)
        return field

    def setEditorData(self, editor, index):
        editor.setEditText(index.data() or '')

    def setModelData(self, editor, model, index):
        was_existing = index.data() == ON_SITE
        value = editor.currentText().strip()
        model.setData(index, value, Qt.ItemDataRole.EditRole)
        if was_existing and value and value != ON_SITE:
            model.setData(index.siblingAtColumn(2), '1', Qt.ItemDataRole.EditRole)


class PartTable(QTableWidget):
    def __init__(self, group, *, fit_rows=False):
        super().__init__(0, 5)
        self.setObjectName('ScriptTable')
        self.setAccessibleName(group + '配件')
        self.setHorizontalHeaderLabels(('配件', '型号 / 规格', '数量', '单位', '备注'))
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(27)
        for column, width in ((0, 119), (2, 44), (3, 39), (4, 54)):
            self.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(column, width)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        if fit_rows:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        else:
            self.setFixedHeight(224)

    def fit_all_rows(self):
        height = self.horizontalHeader().sizeHint().height() + self.verticalHeader().length() + 2 * self.frameWidth()
        if height == self.minimumHeight() == self.maximumHeight():
            return False
        self.setFixedHeight(height)
        return True

    def add_row(self, part):
        row = self.rowCount()
        with QSignalBlocker(self):
            self.insertRow(row)
            self.fill_row(row, part)
        return row

    def fill_row(self, row, part):
        for col, value in enumerate((part.name, part.model, quantity_text(part.shipment), part.unit, part.remark)):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            self.setItem(row, col, item)

    def set_rows(self, rows):
        with QSignalBlocker(self):
            self.setRowCount(0)
            for part in rows:
                self.add_row(part)

    def set_values(self, rows):
        """Put rows back exactly as typed; a draft may hold rows that are not complete yet."""
        with QSignalBlocker(self):
            self.setRowCount(0)
            for values in rows:
                row = self.rowCount()
                self.insertRow(row)
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    self.setItem(row, col, item)

    def values(self):
        for row in range(self.rowCount()):
            yield row, tuple(self.item(row, col).text().strip() for col in range(self.columnCount()))

    def focus_cell(self, row, col, edit=False):
        item = self.item(row, col)
        if item is None:
            return
        self.setFocus()
        self.setCurrentItem(item)
        self.scrollToItem(item)
        if edit:
            self.editItem(item)


class PairDiagram(QWidget):
    def __init__(self, pair):
        super().__init__()
        self.pair = pair
        self.setFixedHeight(82)
        self.setAccessibleName('工控机通过数据线连接显示器，两个设备分别接机柜供电')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        left = QRectF(5, 5, 88, 27)
        right = QRectF(width - 93, 5, 88, 27)
        supply = QRectF(width / 2 - 43, 52, 86, 26)

        def wire(points, color, ready):
            pen = QPen(QColor(color), 1.8)
            if not ready:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            path = QPainterPath(QPointF(*points[0]))
            for point in points[1:]:
                path.lineTo(*point)
            painter.drawPath(path)

        center = width / 2
        send_y = left.center().y()
        power_y = supply.center().y()
        wire(((left.right(), send_y), (center - 32, send_y)), '#2873ab', self.pair.text(self.pair.data))
        wire(((center + 32, send_y), (right.left(), send_y)), '#2873ab', self.pair.text(self.pair.data))
        wire(((left.center().x(), left.bottom()), (left.center().x(), power_y), (supply.left(), power_y)),
             '#a85823', True)
        wire(((right.center().x(), right.bottom()), (right.center().x(), power_y), (supply.right(), power_y)),
             '#a85823', True)
        dark = dark_palette(self)
        ink = QColor('#f0f5fa' if dark else '#263b51')
        painter.setFont(self.font())
        for rect, title in ((left, self.pair.pc_name), (right, '显示器'), (supply, '机柜供电')):
            painter.setPen(QColor('#61768b' if dark else '#c5d4e2'))
            painter.setBrush(QColor('#29394a' if dark else '#edf3f9'))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(ink)
            label = painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(rect.width()) - 8)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
        painter.setPen(QColor('#81bfeb' if dark else '#245e8d'))
        painter.drawText(QRectF(center - 32, 4, 64, 28), Qt.AlignmentFlag.AlignCenter, '数据线')


class WorkstationPair(QFrame):
    def __init__(self, number, catalog, changed, remove, rename, defaults):
        super().__init__()
        self.title = f'配套 {number}'
        self.number = number
        self.pc_name = f'工控机 {number}'
        self.setObjectName('CabinetPair')
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 8)
        box.setSpacing(4)
        header = QHBoxLayout()
        self.title_label = QLabel(self.title)
        self.title_label.setObjectName('CameraSection')
        header.addWidget(self.title_label)
        self.station_label = QLabel()
        self.station_label.setObjectName('Subtle')
        header.addWidget(self.station_label)
        header.addStretch()
        self.preset_button = QPushButton('配套预设')
        self.preset_button.setObjectName('CabinetPairRemove')
        header.addWidget(self.preset_button)
        rename_button = button(header, '重命名工控机', lambda: rename(self))
        rename_button.setObjectName('CabinetPairRemove')
        self.remove_button = button(header, '移除此套', lambda: remove(self))
        self.remove_button.setObjectName('CabinetPairRemove')
        box.addLayout(header)
        self.pc = catalog_combo(catalog.get('工控机', {}), '工控机型号', defaults.get('工控机', ''))
        self.display = catalog_combo(catalog.get('显示器', {}), '显示器型号', defaults.get('显示器', ''))
        self.data = catalog_combo(self.cable_options(catalog, '高清线'), '显示器数据线规格',
                                  defaults.get('高清线', ''), '选择或填写 HDMI / DP 等规格')
        self.diagram = PairDiagram(self)
        self.diagram.setToolTip(self.pc_name)
        box.addWidget(self.diagram)

        form = QFormLayout()
        form.setHorizontalSpacing(9)
        form.setVerticalSpacing(4)
        models = QHBoxLayout()
        models.setSpacing(7)
        models.addWidget(QLabel('工控机'))
        models.addWidget(self.pc, 1)
        models.addWidget(QLabel('显示器'))
        models.addWidget(self.display, 1)
        form.addRow(models)
        form.addRow('数据线', self.data)
        box.addLayout(form)
        self.card_row = QWidget()
        cards = QHBoxLayout(self.card_row)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.addWidget(QLabel('采集卡'))
        self.card = catalog_combo(catalog.get('采集卡', ()), '采集卡型号', placeholder='选择型号或现场已有')
        cards.addWidget(self.card, 1)
        self.card_quantity = QSpinBox()
        self.card_quantity.setRange(1, 999)
        self.card_quantity.setSuffix(' 张')
        self.card_quantity.setAccessibleName('采集卡数量')
        cards.addWidget(self.card_quantity)
        self.card_quantity.valueChanged.connect(changed)
        self.card.currentTextChanged.connect(lambda value: self.card_quantity.setDisabled(value == ON_SITE))
        self.card.currentTextChanged.connect(changed)
        self.card_row.hide()
        box.addWidget(self.card_row)
        self.use_extension = QCheckBox('另配电源延长线')
        box.addWidget(self.use_extension)
        self.extension_fields = QWidget()
        extensions = QFormLayout(self.extension_fields)
        extensions.setContentsMargins(0, 0, 0, 0)
        extensions.setVerticalSpacing(4)
        self.pc_extension = self.add_extension_field(extensions, catalog, '工控机')
        self.display_extension = self.add_extension_field(extensions, catalog, '显示器')
        box.addWidget(self.extension_fields)
        self.extension_fields.hide()
        self.use_extension.toggled.connect(self.extension_fields.setVisible)
        self.use_extension.toggled.connect(changed)
        for field in (self.pc, self.display, self.data, self.pc_extension, self.display_extension):
            field.currentTextChanged.connect(self.diagram.update)
            field.currentTextChanged.connect(changed)

    @staticmethod
    def cable_options(catalog, name):
        return [*(spec for spec in catalog.get(name, {}) if spec != '自带'), INCLUDED]

    @staticmethod
    def extension_models(catalog, device):
        return list(dict.fromkeys([*catalog.get(device + '电源延长线', ()),
                                   *(model for model in catalog.get(device + '电源线', ()) if '延长' in model)]))

    @classmethod
    def add_extension_field(cls, form, catalog, device):
        models = cls.extension_models(catalog, device)
        field = catalog_combo(models, device + '电源延长线规格', placeholder='不需要可留空')
        form.addRow(device + '延长线', field)
        return field

    @staticmethod
    def text(field):
        return field.currentText().strip()

    def parts(self):
        return (
            (self.pc, '工控机', '台'),
            (self.display, '显示器', '台'),
            (self.data, '高清线', '条'),
        )

    def extension_parts(self):
        return ((self.pc_extension, '工控机电源延长线'), (self.display_extension, '显示器电源延长线'))

    def set_identity(self, number, pc_name):
        """Number and name from a saved draft; stations are bound to the number."""
        self.number = number
        self.title = f'配套 {number}'
        self.title_label.setText(self.title)
        self.pc_name = pc_name
        self.diagram.setToolTip(pc_name)
        self.diagram.update()

    def pc_caption(self):
        model = self.text(self.pc)
        if model == ON_SITE:
            return f'{self.pc_name} · 现场已有'
        return f'{self.pc_name} · {model}' if model else self.pc_name

    def draft_state(self):
        fields = tuple((label, self.text(field)) for field, label, _ in self.parts())
        extensions = tuple((label, self.text(field)) for field, label in self.extension_parts())
        return self.title, fields, self.use_extension.isChecked(), extensions, self.pc_name, self.text(self.card), self.card_quantity.value()


class EquipmentNode(QGraphicsRectItem):
    HEADER = 36

    def __init__(self, title, kind, body, width, moved):
        super().__init__()
        self.title, self.kind, self.body, self.moved = title, kind, body, moved
        self.table = None
        self.host_choice = None
        self.proxy = QGraphicsProxyWidget(self)
        self.proxy.setWidget(body)
        self.proxy.setPos(9, self.HEADER + 7)
        self.update_body_size(width)
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
                      QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
                      QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip('拖动标题移动节点，双击放大。按住 Ctrl 点选多个模块。')

    def update_body_size(self, width):
        layout = self.body.layout()
        self.body.setMinimumSize(0, 0)
        self.body.setMaximumSize(16777215, 16777215)
        layout.invalidate()
        layout.activate()
        height = max(layout.totalMinimumSize().height(), layout.totalSizeHint().height())
        self.body.setFixedSize(width - 18, height)
        self.proxy.resize(self.body.size())
        layout.setGeometry(self.body.rect())
        self.setRect(0, 0, width, self.HEADER + height + 16)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.scene():
            self.moved()
        return super().itemChange(change, value)

    def paint(self, painter, option, widget=None):
        dark = dark_palette(self.body)
        rect = self.rect()
        header = QRectF(1, 1, rect.width() - 2, self.HEADER)
        selected = self.isSelected()
        border = '#3275b0' if selected else '#526478' if dark else '#b9c9d8'
        painter.setPen(QPen(QColor(border), 1.8 if selected else 1))
        painter.setBrush(self.body.palette().color(QPalette.ColorRole.Window))
        painter.drawRoundedRect(rect, 9, 9)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#dceaf8' if selected and not dark else '#29394a' if dark else '#e8eff6'))
        painter.drawRoundedRect(header, 8, 8)
        painter.drawRect(QRectF(1, self.HEADER - 6, rect.width() - 2, 7))
        painter.setPen(QColor('#a1b5c7' if dark else '#567089'))
        for y in (13, 19, 25):
            painter.drawLine(12, y, 20, y)
        painter.setPen(QColor('#edf3fa' if dark else '#223951'))
        font = self.body.font()
        font.setBold(True)
        painter.setFont(font)
        text_rect = header.adjusted(28, 0, -14, 0)
        title = painter.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, title)


class WireLegend(QWidget):
    """Short line samples, so the key reads as a legend rather than as clickable tabs."""
    SAMPLE = 22

    def __init__(self):
        super().__init__()
        self.setAccessibleName('线色说明')
        self.setToolTip('实线：已配置的线缆。虚线：缺少该线缆、现场自备，或相机网线还没有指定工控机。')
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def entries(self):
        return (*((text, color, False) for text, color in WIRE_COLORS.items()), ('缺线 / 自备', '#7b8a9b', True))

    def sizeHint(self):
        metrics = self.fontMetrics()
        width = sum(self.SAMPLE + 6 + metrics.horizontalAdvance(text) + 16 for text, _, _ in self.entries())
        return QSize(width, max(28, metrics.height() + 10))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        metrics = self.fontMetrics()
        middle = self.height() / 2
        ink = QColor('#c1cfde' if dark_palette(self) else '#4a5d72')
        x = 0.0
        for text, color, dashed in self.entries():
            pen = QPen(QColor(color), 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(x + 2, middle), QPointF(x + self.SAMPLE, middle))
            x += self.SAMPLE + 6
            painter.setPen(ink)
            width = metrics.horizontalAdvance(text)
            painter.drawText(QRectF(x, 0, width + 2, self.height()), Qt.AlignmentFlag.AlignVCenter, text)
            x += width + 16


class ShippingCanvas(QGraphicsView):
    zoomChanged = Signal(float)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setAccessibleName('设备接线画布')
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setMinimumHeight(375)

    def drawBackground(self, painter, rect):
        dark = dark_palette(self)
        painter.fillRect(rect, QColor('#17222e' if dark else '#f0f5fa'))
        if self.transform().m11() < .48:
            return
        painter.setPen(QPen(QColor('#33475b' if dark else '#bfcedc'), 1.4))
        spacing = 24
        for y in range(int(rect.top()) // spacing * spacing, int(rect.bottom()) + 1, spacing):
            for x in range(int(rect.left()) // spacing * spacing, int(rect.right()) + 1, spacing):
                painter.drawPoint(x, y)

    def set_zoom(self, value):
        current = self.transform().m11()
        target = max(MIN_ZOOM, min(MAX_ZOOM, value))
        if abs(target - current) > 1e-9:
            self.scale(target / current, target / current)
        self.zoomChanged.emit(self.transform().m11())

    def zoom(self, factor):
        self.set_zoom(self.transform().m11() * factor)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoom(1.16 if delta > 0 else 1 / 1.16)
            event.accept()
            return
        super().wheelEvent(event)

    def fit(self, nodes, readable=False):
        """Show every node; with readable, never go below READABLE_ZOOM and show the top of the layout instead."""
        bounds = QRectF()
        for node in nodes:
            bounds |= node.sceneBoundingRect()
        if bounds.isEmpty() or self.viewport().height() <= 1:
            return
        area = bounds.adjusted(-24, -24, 24, 24)
        self.fitInView(area, Qt.AspectRatioMode.KeepAspectRatio)
        scale = self.transform().m11()
        if scale > 1.15:
            self.set_zoom(1.15)
        elif readable and scale < READABLE_ZOOM:
            self.set_zoom(READABLE_ZOOM)
            visible = self.viewport().height() / READABLE_ZOOM
            top = area.center().y() if area.height() <= visible else area.top() + visible / 2
            self.centerOn(area.center().x(), top)
        else:
            self.zoomChanged.emit(scale)

    def focus_node(self, node):
        current = self.transform().m11()
        if current < .98:
            self.zoom(.98 / current)
        self.centerOn(node)

    def mouseDoubleClickEvent(self, event):
        node = self.itemAt(event.position().toPoint())
        if isinstance(node, EquipmentNode):
            self.focus_node(node)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


@dataclass(frozen=True)
class Check:
    text: str
    node: EquipmentNode | None = None
    row: int = -1
    col: int = 0
    error: bool = True
    field: QWidget | None = None
    cabinet_tab: int | None = None


class ShippingPage(QWidget):
    def __init__(self, draft_path=None, autosave=None):
        super().__init__()
        self.bundled_catalog, self.templates = shipping_defaults()
        self.library = ShippingLibrary()
        self.catalog = self.library.merged_catalog(self.bundled_catalog)
        self.last_export = None
        self.stations = []
        self.pairs = []
        self.wires = []
        self._moving_nodes = False
        self._restoring = False
        self.station_number = 0
        self.exported_state = None
        self.initial_state = None
        self.saved_state = None
        self.cabinet = self.plc = None
        self._first_view = True
        self.check_summary = ''
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        self.documents = Path(documents) if documents else None
        self.destination = Path(documents or Path.home()) / 'VTStudioToolbox' / '发货清单'
        # A partial draft implementation must not prevent the toolbox from opening.
        # Enable persistence only when both ends of the save/restore path exist.
        self.draft_path = Path(draft_path) if draft_path else default_draft_path()
        save_autosave = getattr(self, 'save_autosave', None)
        restore_autosave = getattr(self, 'restore_autosave', None)
        requested_autosave = not unattended() if autosave is None else autosave
        self.autosave_enabled = requested_autosave and callable(save_autosave) and callable(restore_autosave)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(800)
        if self.autosave_enabled:
            self.autosave_timer.timeout.connect(save_autosave)
        self.autosaved_at = None
        self.autosave_error = ''

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        header = QHBoxLayout()
        self.project_name = QLineEdit()
        self.project_name.setPlaceholderText('填写项目名称')
        self.customer = QLineEdit()
        self.customer.setPlaceholderText('选填')
        for label_text, field, stretch in (('项目名称', self.project_name, 3), ('客户', self.customer, 2)):
            label = QLabel(label_text)
            label.setBuddy(field)
            header.addWidget(label)
            header.addWidget(field, stretch)
        save_draft = getattr(self, 'save_draft_file', None)
        open_draft = getattr(self, 'open_draft_file', None)
        if callable(save_draft) and callable(open_draft):
            self.draft_button = QPushButton('草稿')
            draft_menu = QMenu(self.draft_button)
            draft_menu.addAction('保存草稿到文件…', save_draft)
            draft_menu.addAction('打开草稿文件…', open_draft)
            self.draft_button.setMenu(draft_menu)
            header.addWidget(self.draft_button)
        button(header, '新开一单', self.new_order)
        layout.addLayout(header)

        tools = QHBoxLayout()
        self.add_station_button = button(tools, '添加工位', self.add_station)
        button(tools, '自动布局', self.auto_layout)
        button(tools, '配件库', self.open_catalog)
        tools.addSpacing(10)
        zoom_out = button(tools, '−', lambda: self.canvas.zoom(1 / 1.2))
        zoom_out.setToolTip('缩小（按住 Ctrl 滚动滚轮也可缩放）')
        self.zoom_button = button(tools, '100%', lambda: self.canvas.set_zoom(1.0))
        self.zoom_button.setToolTip('当前缩放；点击恢复 100%')
        zoom_in = button(tools, '+', lambda: self.canvas.zoom(1.2))
        zoom_in.setToolTip('放大（按住 Ctrl 滚动滚轮也可缩放）')
        for widget, width in ((zoom_out, 40), (self.zoom_button, 66), (zoom_in, 40)):
            widget.setFixedWidth(width)
        overview = button(tools, '全览', self.overview)
        overview.setToolTip('缩小到能看到全部节点')
        tools.addStretch()
        tools.addWidget(WireLegend())
        layout.addLayout(tools)
        self.canvas = ShippingCanvas()
        self.canvas.zoomChanged.connect(lambda scale: self.zoom_button.setText(f'{round(scale * 100)}%'))
        self.add_alignment_menu(tools)
        layout.addWidget(self.canvas, 1)

        footer = QHBoxLayout()
        self.check_label = QLabel()
        self.check_label.setObjectName('Subtle')
        footer.addWidget(self.check_label, 1)
        self.check_button = QPushButton('查看校验')
        self.check_menu = QMenu(self.check_button)
        self.check_button.setMenu(self.check_menu)
        footer.addWidget(self.check_button)
        self.path_button = QPushButton()
        path_menu = QMenu(self.path_button)
        path_menu.addAction('更改导出文件夹…', self.choose_directory)
        path_menu.addAction('打开导出文件夹', self.open_directory)
        self.path_button.setMenu(path_menu)
        footer.addWidget(self.path_button)
        self.open_output = button(footer, '打开 Excel', self.open_last_export)
        self.open_output.hide()
        self.export_button = button(footer, '导出 Excel', self.export)
        self.export_button.setObjectName('Primary')
        layout.addLayout(footer)
        self.message = QLabel()
        self.message.setObjectName('Message')
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)
        self.project_name.textChanged.connect(self.refresh)
        self.customer.textChanged.connect(self.refresh)
        self.show_destination()
        self.reset_canvas()
        if self.autosave_enabled:
            restore_autosave()

    def showEvent(self, event):
        super().showEvent(event)
        if self._first_view:
            QTimer.singleShot(0, self.fit_canvas)

    def nodes(self):
        return tuple(node for node in (self.cabinet, self.plc, *self.stations) if node is not None)

    def add_alignment_menu(self, tools):
        align = QPushButton('模块对齐')
        align.setToolTip('按住 Ctrl 点选多个模块的标题')
        menu = QMenu(align)
        align.setMenu(menu)
        tools.insertWidget(2, align)
        hint = menu.addAction('按住 Ctrl 点选模块标题')
        hint.setEnabled(False)
        menu.addSeparator()
        self.align_actions = {}
        for label, axis, mode in (
            ('左对齐', 'x', 'leading'), ('水平居中', 'x', 'center'), ('右对齐', 'x', 'trailing'),
            ('顶端对齐', 'y', 'leading'), ('垂直居中', 'y', 'center'), ('底端对齐', 'y', 'trailing'),
            ('水平等距分布', 'x', 'distribute'), ('垂直等距分布', 'y', 'distribute'),
        ):
            action = menu.addAction(label)
            action.triggered.connect(lambda _, axis=axis, mode=mode: self.align_selected(axis, mode))
            self.align_actions[(axis, mode)] = action
        self.canvas.scene().selectionChanged.connect(self.update_alignment_actions)
        self.update_alignment_actions()

    def update_alignment_actions(self):
        count = len(self.canvas.scene().selectedItems())
        for (_, mode), action in self.align_actions.items():
            action.setEnabled(count >= (3 if mode == 'distribute' else 2))

    def align_selected(self, axis, mode):
        nodes = self.canvas.scene().selectedItems()
        if len(nodes) < (3 if mode == 'distribute' else 2):
            return
        horizontal = axis == 'x'
        # Node coordinates, excluding the paint pen, define the visible edge and spacing.
        edges = [(node.x(), node.rect().width(), node) if horizontal
                 else (node.y(), node.rect().height(), node) for node in nodes]
        edges.sort(key=lambda item: (item[0], item[2].title))
        start = edges[0][0]
        stop = max(position + size for position, size, _ in edges)
        if mode == 'distribute':
            used = sum(size for _, size, _ in edges)
            gap = max(0, (stop - start - used) / (len(edges) - 1))
        self._moving_nodes = True
        try:
            cursor = start
            for _, size, node in edges:
                if mode == 'distribute':
                    position = cursor
                    cursor += size + gap
                elif mode == 'center':
                    position = (start + stop - size) / 2
                elif mode == 'trailing':
                    position = stop - size
                else:
                    position = start
                if horizontal:
                    node.setPos(position, node.y())
                else:
                    node.setPos(node.x(), position)
        finally:
            self._moving_nodes = False
        self.sync_wires()
        self.update_bounds()

    def auto_layout(self, checked=False):
        cabinet, plc = self.cabinet, self.plc
        if cabinet is None or plc is None:
            return
        station_width = max((node.rect().width() for node in self.stations), default=443)
        station_height = max((node.rect().height() for node in self.stations), default=0)
        columns = min(len(self.stations) or 1, max(2, min(4, self.canvas.viewport().width() // 440)))
        row_width = columns * station_width + (columns - 1) * STATION_COLUMN_GAP
        cabinet_x = max(0, (row_width - cabinet.rect().width()) / 2)
        plc_y = 30
        self.station_start = max(cabinet.rect().height(), plc_y + plc.rect().height()) + 76
        self._moving_nodes = True
        try:
            cabinet.setPos(cabinet_x, 0)
            plc.setPos(cabinet_x + cabinet.rect().width() + 108, plc_y)
            for index, node in enumerate(self.stations):
                row, col = divmod(index, columns)
                node.setPos(col * (station_width + STATION_COLUMN_GAP), self.station_start + row * (station_height + 54))
        finally:
            self._moving_nodes = False
        self.sync_wires()
        self.update_bounds()

    def refresh_theme(self):
        for node in self.nodes():
            self.style_node(node)
        self.sync_wires()
        self.update_bounds()

    def style_node(self, node):
        # Proxy widgets belong to the scene, outside the main window's style inheritance.
        key = widget_theme(self)
        if node.body.property('vtTheme') != key:
            node.body.setProperty('vtTheme', key)
            node.body.setStyleSheet(STYLESHEETS[key] + (
                'QFrame#CabinetPair { border:1px solid #bfcedd; border-radius:7px; background:#f9fbfd; }'
                'QPushButton#CabinetPairRemove { min-height:17px; padding:3px 8px; }'
                if node.kind == 'cabinet' else ''))
            node.body.ensurePolished()
            for combo in node.body.findChildren(QComboBox):
                style_control(combo)
            if node is self.cabinet:
                self.resize_cabinet()
            else:
                node.update_body_size(int(node.rect().width()))

    def fit_canvas(self):
        if self.isVisible():
            self.update_bounds()
            self.canvas.fit(self.nodes(), readable=True)
            self._first_view = False

    def overview(self):
        """Show the layout with a readable zoom floor."""
        self.update_bounds()
        self.canvas.fit(self.nodes(), readable=True)
        self._first_view = False

    def update_bounds(self):
        bounds = self.canvas.scene().itemsBoundingRect()
        self.canvas.setSceneRect(bounds.adjusted(-240, -180, 240, 180))

    def reset_canvas(self):
        self._first_view = True
        self.wires.clear()
        self.stations.clear()
        self.pairs.clear()
        self.cabinet = self.plc = None
        self.canvas.scene().clear()
        self.station_number = 0
        self.pair_number = 0
        cabinet_rows = (material('电器板', unit='套', count=1), material('空调', unit='台'),
                        material('光源控制器', unit='台'))
        self.cabinet = self.make_parts_node('机柜', 'cabinet', cabinet_rows, CABINET_SINGLE_WIDTH)
        self.cabinet.setPos(115, 0)
        self.resize_cabinet()
        self.station_start = self.cabinet.sceneBoundingRect().bottom() + 72
        self.plc = self.make_plc()
        self.plc.setPos(805, 30)
        self.add_station(initial=True)
        self.add_station(initial=True)
        self.initial_state = self.draft_state()
        self.refresh()
        self.fit_canvas()

    def make_parts_node(self, title, kind, rows, width):
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(1, 0, 1, 0)
        box.setSpacing(5)
        presets = QPushButton('机柜预设' if kind == 'cabinet' else '工位预设')
        if kind == 'cabinet':
            box = self.add_cabinet_fields(box, presets)
        host_choice = None
        if kind == 'station':
            assignment = QHBoxLayout()
            field_label = QLabel('对应工控机')
            host_choice = CanvasCombo()
            host_choice.setAccessibleName(title + '对应工控机')
            style_control(host_choice)
            field_label.setBuddy(host_choice)
            assignment.addWidget(field_label)
            assignment.addWidget(host_choice, 1)
            box.addLayout(assignment)
        table = PartTable(title, fit_rows=kind == 'cabinet')
        table.setItemDelegateForColumn(1, PartModelDelegate(table, self))
        table.set_rows(rows)
        if kind == 'cabinet':
            table.fit_all_rows()
        box.addWidget(table)
        actions = QHBoxLayout()
        actions.setSpacing(5)
        box.addLayout(actions)
        add = button(actions, '添加配件', lambda: self.add_part(node))
        add.setToolTip('从内置型号库选择，或自定义配件')
        edit = QPushButton('编辑配件')
        edit_menu = QMenu(edit)
        edit_menu.addAction('编辑所选配件', lambda: self.edit_part(node))
        edit_menu.addAction('删除所选配件', lambda: self.remove_part(node))
        edit.setMenu(edit_menu)
        edit.setEnabled(False)
        actions.addWidget(edit)
        table.itemSelectionChanged.connect(lambda: edit.setEnabled(bool(table.selectedItems())))
        if kind == 'station':
            actions.addWidget(presets)
        actions.addStretch()
        if kind == 'station':
            button(actions, '重命名', lambda: self.rename_station(node))
            button(actions, '移除工位', lambda: self.remove_station(node))
        node = EquipmentNode(title, kind, body, width, self.sync_wires)
        node.table = table
        node.host_choice = host_choice
        self.configure_presets(presets, kind, node)
        if host_choice is not None:
            host_choice.currentIndexChanged.connect(self.refresh)
        self.style_node(node)
        table.itemChanged.connect(self.part_changed)
        self.canvas.scene().addItem(node)
        return node

    def add_cabinet_fields(self, layout, presets):
        fields = QHBoxLayout()
        self.cabinet_type = catalog_combo(CABINET_TYPES, '柜体名称', CABINET_TYPES[0], '输入柜体名称')
        self.cabinet_model = catalog_combo((), '柜体型号', placeholder='选型号或手填，无型号可留空')
        fields.addWidget(QLabel('柜体'))
        fields.addWidget(self.cabinet_type, 2)
        fields.addWidget(QLabel('型号'))
        fields.addWidget(self.cabinet_model, 3)
        fields.addWidget(presets)
        layout.addLayout(fields)
        self.cabinet_type.currentTextChanged.connect(self.load_cabinet_models)
        self.cabinet_model.currentTextChanged.connect(self.refresh)

        self.cabinet_tabs = QTabWidget()
        layout.addWidget(self.cabinet_tabs)
        pair_panel = QWidget()
        panel = QVBoxLayout(pair_panel)
        panel.setContentsMargins(0, 5, 0, 0)
        panel.setSpacing(4)
        tools = QHBoxLayout()
        self.add_pair_button = button(tools, '增加一套', self.add_pair)
        self.add_pair_button.setObjectName('CabinetPairRemove')
        self.pair_count = QLabel()
        self.pair_count.setObjectName('Subtle')
        tools.addWidget(self.pair_count)
        tools.addStretch()
        panel.addLayout(tools)

        self.pair_layout = QGridLayout()
        self.pair_layout.setSpacing(7)
        self.pair_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        panel.addLayout(self.pair_layout)
        self.cabinet_tabs.addTab(pair_panel, '工控机与显示器')
        shared = QWidget()
        shared_layout = QVBoxLayout(shared)
        shared_layout.setContentsMargins(0, 5, 0, 0)
        shared_layout.setSpacing(5)
        self.cabinet_tabs.addTab(shared, '机柜公用配件')
        self.cabinet_tabs.currentChanged.connect(self.resize_cabinet)
        self.load_cabinet_models()
        self.add_pair(initial=True)
        return shared_layout

    def load_cabinet_models(self):
        model = self.cabinet_model.currentText()
        with QSignalBlocker(self.cabinet_model):
            self.cabinet_model.clear()
            self.cabinet_model.addItems(model_options(self.catalog.get(self.cabinet_type.currentText().strip(), {})))
            self.cabinet_model.setEditText(model)
        self.refresh()

    def add_pair(self, checked=False, *, initial=False):
        self.pair_number += 1
        names = {pair.pc_name for pair in self.pairs}
        while f'工控机 {self.pair_number}' in names:
            self.pair_number += 1
        defaults = {}
        if initial:
            rows = next((rows for key, rows in self.templates.items() if key.startswith('工位')), ())
            defaults = {part.name: part.model for part in rows}
        pair = WorkstationPair(self.pair_number, self.catalog, self.refresh, self.remove_pair, self.rename_pc, defaults)
        self.pairs.append(pair)
        self.configure_presets(pair.preset_button, 'pair', pair)
        pair.pc.currentTextChanged.connect(self.update_station_hosts)
        self.layout_pairs()
        pair.use_extension.toggled.connect(self.resize_cabinet)
        pair.ensurePolished()
        for combo in pair.findChildren(QComboBox):
            style_control(combo)
        pair.show()
        self.update_pair_count()
        self.update_station_hosts()
        if not initial:
            QTimer.singleShot(0, pair, lambda: self.focus_new_pair(pair))

    def focus_new_pair(self, pair):
        if pair in self.pairs:
            pair.pc.setFocus()
            self.reveal_cabinet_field(pair.pc)

    def remove_pair(self, pair):
        if len(self.pairs) <= 1:
            return
        _, fields, _, extensions, _, card, _ = pair.draft_state()
        used_by = [station.title for station in self.stations if station.host_choice.currentData() == pair.number]
        if used_by or card or any(value for _, value in (*fields, *extensions)):
            question = f'移除机柜内的{pair.title}及其备料？'
            if used_by:
                question += f'\n以下工位需要重新指定工控机：{"、".join(used_by)}'
            if QMessageBox.question(self, '移除配套', question) != QMessageBox.StandardButton.Yes:
                return
        self.pairs.remove(pair)
        self.pair_layout.removeWidget(pair)
        pair.hide()
        pair.deleteLater()
        self.layout_pairs()
        self.update_pair_count()
        self.update_station_hosts()

    def rename_pc(self, pair):
        name, accepted = QInputDialog.getText(self, '重命名工控机', '工控机名称', text=pair.pc_name)
        if not accepted:
            return
        name = name.strip()
        if not name or any(other is not pair and other.pc_name.casefold() == name.casefold() for other in self.pairs):
            self.show_message('请输入未被其他工控机使用的名称。', True)
            return
        pair.pc_name = name
        pair.diagram.setToolTip(name)
        pair.diagram.update()
        self.update_station_hosts()

    def update_station_hosts(self, *_):
        options = [(pair.pc_caption(), pair.number) for pair in self.pairs]
        for station in self.stations:
            choice = station.host_choice
            existing = choice.currentData()
            with QSignalBlocker(choice):
                choice.clear()
                choice.addItem('请选择工控机', None)
                for title, pair_id in options:
                    choice.addItem(title, pair_id)
                choice.setCurrentIndex(max(0, choice.findData(existing)))
        self.refresh()

    def layout_pairs(self):
        columns = 2 if len(self.pairs) > 1 else 1
        self.pair_layout.setColumnStretch(0, 1)
        self.pair_layout.setColumnStretch(1, columns - 1)
        for index, pair in enumerate(self.pairs):
            self.pair_layout.removeWidget(pair)
            row, col = divmod(index, columns)
            self.pair_layout.addWidget(pair, row, col, Qt.AlignmentFlag.AlignTop)
    def update_pair_count(self):
        self.pair_count.setText(f'{len(self.pairs)} 套')
        for pair in self.pairs:
            pair.remove_button.setEnabled(len(self.pairs) > 1)
        self.resize_cabinet()

    def resize_cabinet(self, *_):
        cabinet = self.cabinet
        if cabinet is None:
            return
        before = cabinet.sceneBoundingRect()
        cabinet.table.fit_all_rows()
        for pair in self.pairs:
            pair.layout().invalidate()
            pair.updateGeometry()
        self.pair_layout.invalidate()
        for index in range(self.cabinet_tabs.count()):
            page = self.cabinet_tabs.widget(index)
            vertical = QSizePolicy.Policy.Preferred if index == self.cabinet_tabs.currentIndex() else QSizePolicy.Policy.Ignored
            page.setSizePolicy(QSizePolicy.Policy.Preferred, vertical)
            page.layout().invalidate()
            page.updateGeometry()
        active_layout = self.cabinet_tabs.currentWidget().layout()
        content_height = max(active_layout.totalSizeHint().height(), active_layout.totalMinimumSize().height())
        tab_height = self.cabinet_tabs.tabBar().sizeHint().height()
        self.cabinet_tabs.setFixedHeight(content_height + tab_height + 6)
        width = CABINET_DOUBLE_WIDTH if len(self.pairs) > 1 else CABINET_SINGLE_WIDTH
        cabinet.update_body_size(width)
        after = cabinet.sceneBoundingRect()
        if before == after:
            return
        height_change = after.height() - before.height()
        self._moving_nodes = True
        try:
            for station in self.stations:
                if station.sceneBoundingRect().top() >= before.bottom():
                    station.moveBy(0, height_change)
        finally:
            self._moving_nodes = False
        plc_bottom = self.plc.sceneBoundingRect().bottom() if self.plc else 0
        self.station_start = max(after.bottom(), plc_bottom) + 76
        if any(after.intersects(node.sceneBoundingRect()) for node in self.nodes() if node is not cabinet):
            self.auto_layout()
        else:
            self.sync_wires()
            self.update_bounds()

    def reveal_cabinet_field(self, field, rect=None):
        if not self.isVisible():
            return
        top_left = field.mapTo(self.cabinet.body, rect.topLeft() if rect is not None else QPoint())
        size = rect.size() if rect is not None else field.size()
        bounds = self.cabinet.proxy.mapRectToScene(QRectF(QPointF(top_left), QSizeF(size)))
        self.canvas.ensureVisible(bounds, 20, 20)

    def make_plc(self):
        body = QWidget()
        form = QFormLayout(body)
        form.setContentsMargins(7, 2, 7, 4)
        form.setSpacing(6)
        self.plc_self = QCheckBox('通讯线由现场自备')
        form.addRow(self.plc_self)
        self.plc_cores = QSpinBox()
        self.plc_cores.setRange(1, 128)
        self.plc_cores.setValue(8)
        self.plc_needed = QSpinBox()
        self.plc_needed.setRange(0, 128)
        self.plc_needed.setSpecialValueText('待确认')
        self.plc_length = QLineEdit()
        self.plc_length.setPlaceholderText('请输入长度')
        form.addRow('发货线缆芯数', self.plc_cores)
        form.addRow('现场需要芯数', self.plc_needed)
        form.addRow('线缆长度 / m', self.plc_length)
        description = QLabel('机台 PLC 由现场提供')
        description.setObjectName('Subtle')
        form.addRow(description)
        self.plc_self.toggled.connect(self.toggle_plc)
        self.plc_cores.valueChanged.connect(self.refresh)
        self.plc_needed.valueChanged.connect(self.refresh)
        self.plc_length.textChanged.connect(self.refresh)
        node = EquipmentNode('机台 PLC', 'plc', body, 284, self.sync_wires)
        self.style_node(node)
        self.canvas.scene().addItem(node)
        return node

    def toggle_plc(self, supplied):
        for field in (self.plc_cores, self.plc_needed, self.plc_length):
            field.setEnabled(not supplied)
        self.refresh()

    def add_station(self, checked=False, *, initial=False):
        self.station_number += 1
        names = {node.title for node in self.stations}
        while f'工位 {self.station_number}' in names:
            self.station_number += 1
        rows = [material(name, unit='条' if name.endswith('线') else '个') for name in
                ('相机', '镜头', '相机支架', '相机网线', '相机电源线', '光源', '光源延长线')]
        node = self.make_parts_node(f'工位 {self.station_number}', 'station', rows, 443)
        index = 0
        spacing = node.rect().height() + 54
        while True:
            position = QPointF((index % 2) * 549, self.station_start + (index // 2) * spacing)
            if not any(node.rect().translated(position).intersects(other.sceneBoundingRect()) for other in self.nodes()):
                break
            index += 1
        node.setPos(position)
        self.stations.append(node)
        self.update_station_hosts()
        if len(self.pairs) == 1:
            node.host_choice.setCurrentIndex(1)
        self.update_bounds()
        if not initial:
            self.canvas.centerOn(node)

    def remove_station(self, node):
        if any(amount not in {'', '0'} for _, (_, _, amount, _, _) in node.table.values()):
            if QMessageBox.question(self, '移除工位', f'移除{node.title}及其发货明细？') != QMessageBox.StandardButton.Yes:
                return
        self.stations.remove(node)
        self.canvas.scene().removeItem(node)
        node.proxy.setWidget(None)
        node.body.deleteLater()
        self.refresh()
        self.update_bounds()

    def rename_station(self, node):
        name, accepted = QInputDialog.getText(self, '重命名工位', '工位名称', text=node.title)
        if not accepted:
            return
        name = name.strip()
        if (not name or name.startswith('机柜 / 配套 ') or
            any(other is not node and other.title == name for other in self.nodes())):
            self.show_message('请输入未被其他节点使用的工位名称。', True)
            return
        node.title = name
        node.table.setAccessibleName(name + '配件')
        node.host_choice.setAccessibleName(name + '对应工控机')
        node.update()
        self.refresh()

    def part_changed(self, item):
        table = item.tableWidget()
        with QSignalBlocker(table):
            item.setToolTip(item.text())
            model, amount = table.item(item.row(), 1), table.item(item.row(), 2)
            if model is not None and amount is not None and model.text().strip() == ON_SITE:
                amount.setText('0')
                amount.setToolTip('0')
        self.refresh()

    def open_catalog(self):
        CatalogDialog(self).exec()

    def reload_catalog(self):
        self.catalog = self.library.merged_catalog(self.bundled_catalog)
        self.load_cabinet_models()
        for pair in self.pairs:
            fields = ((pair.pc, self.catalog.get('工控机', ())),
                      (pair.display, self.catalog.get('显示器', ())),
                      (pair.data, pair.cable_options(self.catalog, '高清线')),
                      (pair.card, self.catalog.get('采集卡', ())),
                      (pair.pc_extension, pair.extension_models(self.catalog, '工控机')),
                      (pair.display_extension, pair.extension_models(self.catalog, '显示器')))
            for field, models in fields:
                value = field.currentText()
                with QSignalBlocker(field):
                    field.clear()
                    field.addItems(model_options(models))
                    field.setEditText(value)

    def part_catalog(self, node):
        if node.kind == 'cabinet':
            return {name: choices for name, choices in self.catalog.items()
                    if name not in PAIRED_NAMES and name not in CABINET_TYPES}
        return {name: choices for name, choices in self.catalog.items() if name != '采集卡'}

    def add_part(self, node):
        dialog = MaterialDialog(self, self.part_catalog(node))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        part = dialog.material
        if node.kind == 'cabinet' and (part.name in PAIRED_NAMES or part.name in CABINET_TYPES):
            self.show_message('柜体请在型号栏填写，工控机、显示器及连线请在配套框内填写。', True)
            return
        rows = tuple(node.table.values())
        target = next((row for row, (name, model, _, unit, remark) in rows
                       if (name, model, unit) == part.key and remark == part.remark), None)
        if target is not None:
            item = node.table.item(target, 2)
            try:
                item.setText(quantity_text(quantity(quantity(item.text() or '0') + part.shipment)))
            except ShippingError as error:
                self.show_message(str(error), True)
                return
        else:
            target = next((row for row, (name, model, count, _, _) in rows
                           if name == part.name and not model and count in {'', '0'}), None)
            if target is None:
                target = node.table.add_row(part)
            else:
                with QSignalBlocker(node.table):
                    node.table.fill_row(target, part)
        node.table.focus_cell(target, 2)
        self.refresh()

    def edit_part(self, node):
        table = node.table
        selected = table.selectedItems()
        if not selected:
            return
        row = selected[0].row()
        original = tuple(table.item(row,col).text() for col in range(table.columnCount()))
        dialog = MaterialDialog(self, self.part_catalog(node), initial=original)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if node.kind == 'cabinet' and dialog.material.name in PAIRED_NAMES | set(CABINET_TYPES):
            self.show_message('柜体请在型号栏填写，工控机、显示器及连线请在配套框内填写。', True)
            return
        with QSignalBlocker(table):
            table.fill_row(row, dialog.material)
        table.selectRow(row)
        self.refresh()

    def remove_part(self, node):
        selected = node.table.selectedItems()
        if selected:
            node.table.removeRow(selected[0].row())
            self.refresh()

    def configure_presets(self, owner, scope, target):
        menu = QMenu(owner)
        owner.setMenu(menu)
        menu.aboutToShow.connect(lambda: self.build_preset_menu(menu, scope, target))

    def build_preset_menu(self, menu, scope, target):
        menu.clear()
        menu.addAction('保存当前为预设…', lambda: self.save_scope_preset(scope, target))
        saved = self.library.presets[scope]
        if saved:
            menu.addSeparator()
            for name in sorted(saved):
                menu.addAction(name).triggered.connect(lambda _, name=name: self.apply_scope_preset(scope, target, name))
            menu.addAction('删除自定义预设…', lambda: self.delete_scope_preset(scope))
        built_in = ('机柜配件', '公共配件') if scope == 'cabinet' else tuple(
            name for name in self.templates if name.startswith('工位')) if scope == 'station' else ()
        if built_in:
            default_menu = menu.addMenu('内置配件模板')
            for name in built_in:
                default_menu.addAction(name).triggered.connect(lambda _, name=name: self.apply_preset(target, name))

    def capture_scope(self, scope, target):
        if scope == 'pair':
            return {
                'pc': target.text(target.pc), 'display': target.text(target.display), 'data': target.text(target.data),
                'card': target.text(target.card), 'card_quantity': target.card_quantity.value(),
                'use_extension': target.use_extension.isChecked(),
                'pc_extension': target.text(target.pc_extension), 'display_extension': target.text(target.display_extension),
            }
        rows = []
        for row, (name, model, count, unit, remark) in target.table.values():
            try:
                count = quantity_text(quantity(count or '0'))
            except ShippingError as error:
                raise ShippingError(f'第 {row + 1} 行：{error}') from error
            if not name or (count != '0' and (not unit or unit == '请核对字典')):
                raise ShippingError(f'第 {row + 1} 行请补齐配件名称和单位。')
            rows.append([name, model, count, unit, remark])
        record = {'rows': rows}
        if scope == 'cabinet':
            record['cabinet_type'] = self.cabinet_type.currentText().strip()
            record['cabinet_model'] = self.cabinet_model.currentText().strip()
        return record

    def save_scope_preset(self, scope, target):
        try:
            record = self.capture_scope(scope, target)
        except ShippingError as error:
            self.show_message(str(error), True)
            return
        name, accepted = QInputDialog.getText(self, '保存预设', '预设名称')
        if not accepted:
            return
        name = name.strip()
        if not name or len(name) > 50:
            self.show_message('预设名称请填写 1～50 个字符。', True)
            return
        if name in self.library.presets[scope] and QMessageBox.question(
                self, '覆盖预设', f'用当前设置覆盖「{name}」？') != QMessageBox.StandardButton.Yes:
            return
        try:
            self.library.set_preset(scope, name, record)
        except (OSError, ShippingError) as error:
            self.show_message(f'保存预设失败 · {error}', True)
            return
        self.show_message(f'已保存预设「{name}」')

    def apply_scope_preset(self, scope, target, name):
        if QMessageBox.question(self, '应用预设', f'用「{name}」替换当前框内的配置？') != QMessageBox.StandardButton.Yes:
            return
        record = self.library.presets[scope][name]
        try:
            self.restore_scope(scope, target, record)
        except (KeyError, TypeError, ValueError) as error:
            self.show_message(f'无法应用预设 · {error}', True)
            return
        self.refresh()
        self.show_message(f'已应用预设「{name}」')

    def restore_scope(self, scope, target, record):
        if scope == 'pair':
            fields = ('pc', 'display', 'data', 'pc_extension', 'display_extension')
            values = [record[key] for key in fields]
            extension = record['use_extension']
            card, count = record.get('card', ''), record.get('card_quantity', 1)
            if (not all(isinstance(value, str) for value in (*values, card)) or type(extension) is not bool
                    or type(count) is not int or not 1 <= count <= target.card_quantity.maximum()):
                raise ShippingError('配套字段格式无效。')
            for key, value in zip(fields, values):
                getattr(target, key).setEditText(value)
            target.use_extension.setChecked(extension)
            target.card.setEditText(card)
            target.card_quantity.setValue(count)
            return
        rows = record['rows']
        if not isinstance(rows, list) or not all(
                isinstance(row, list) and len(row) == 5 and all(isinstance(value, str) for value in row) for row in rows):
            raise ShippingError('配件表格式无效。')
        parts = [material(name, model, unit, quantity(count), remark) for name,model,count,unit,remark in rows]
        if scope == 'cabinet':
            kind, model = record['cabinet_type'], record['cabinet_model']
            if not isinstance(kind, str) or not isinstance(model, str):
                raise ShippingError('柜体字段格式无效。')
            self.cabinet_type.setEditText(kind)
            self.cabinet_model.setEditText(model)
        target.table.set_rows(parts)

    def delete_scope_preset(self, scope):
        names = sorted(self.library.presets[scope])
        name, accepted = QInputDialog.getItem(self, '删除预设', '选择要删除的自定义预设', names, 0, False)
        if not accepted or QMessageBox.question(self, '删除预设', f'删除「{name}」？') != QMessageBox.StandardButton.Yes:
            return
        try:
            self.library.set_preset(scope, name, None)
        except (OSError, ShippingError) as error:
            self.show_message(f'删除预设失败 · {error}', True)
            return
        self.show_message(f'已删除预设「{name}」')

    def apply_preset(self, node, key):
        if key == '机柜配件':
            rows = tuple(part for group in self.templates.values() for part in group
                         if part.name in CABINET_NAMES and part.name not in PAIRED_NAMES)
        elif key == '公共配件':
            rows = tuple(part for part in self.templates[key] if part.name not in {*CABINET_TYPES, *PAIRED_NAMES, '排废信号线'})
        else:
            rows = tuple(part for part in self.templates[key] if part.name not in CABINET_NAMES)
        by_name = {part.name: part for part in rows}
        for alias, name in (('光源', '光源（光源+底座）'), ('相机支架', '光源/相机支架（底座+杆子）')):
            if name in by_name:
                by_name[alias] = by_name[name]
        with QSignalBlocker(node.table):
            applied = set()
            for row, (name, _, _, _, _) in node.table.values():
                part = by_name.get(name)
                if part is not None and part.name not in applied:
                    self.fill_preset(node.table, row, part)
                    applied.add(part.name)
            for part in rows:
                if part.name not in applied:
                    self.fill_preset(node.table, node.table.add_row(part), part)
                    applied.add(part.name)
        self.refresh()

    def fill_preset(self, table, row, part):
        unit = part.unit
        if unit == '请核对字典':
            model_group = '光源' if part.name in LIGHT_NAMES else part.name
            unit = next((value for value in self.catalog.get(model_group, {}).get(part.model, ())
                         if value and value != '请核对字典'), '')
            if not unit:
                unit = {'单屏机柜': '台', '光源/相机支架（底座+杆子）': '套'}.get(part.name, '')
        table.fill_row(row, material(part.name, part.model, unit, part.shipment, part.remark))

    def sync_wires(self):
        if self._moving_nodes:
            return
        scene = self.canvas.scene()
        for wire in self.wires:
            scene.removeItem(wire)
        self.wires.clear()
        if self.cabinet is None or self.plc is None:
            return
        cabinet = self.cabinet.sceneBoundingRect()
        hosts = {pair.number: pair for pair in self.pairs}
        exits = {}
        targets = [(self.plc, [('PLC 通讯线', 0, self.plc_self.isChecked())])]
        for station in self.stations:
            entries = tuple(station.table.values())
            has_wire = self.has_part(entries, LIGHT_CABLE_NAMES)
            wires = [('相机网线', -1, not self.has_part(entries, {'相机网线'})),
                     ('相机电源线', 0, not self.has_part(entries, {'相机电源线'}))]
            if has_wire or self.has_part(entries, LIGHT_NAMES):
                wires.append(('光源线', 1, not has_wire))
            targets.append((station, wires))
        for target, wires in targets:
            bounds = target.sceneBoundingRect()
            delta = bounds.center() - cabinet.center()
            vertical = abs(delta.y()) / (cabinet.height() + bounds.height()) >= abs(delta.x()) / (cabinet.width() + bounds.width())
            outward = delta.y() >= 0 if vertical else delta.x() >= 0
            along = bounds.center().x() if vertical else bounds.center().y()
            exits.setdefault((vertical, outward), []).append((along, target, wires))
        for (vertical, outward), edge_targets in exits.items():
            # Allocate one evenly spaced group of sockets per device on this edge.
            edge_targets.sort(key=lambda entry: entry[0])
            edge_start = cabinet.left() if vertical else cabinet.top()
            edge_size = cabinet.width() if vertical else cabinet.height()
            pitch = edge_size / (len(edge_targets) + 1)
            separation = min(13, pitch / 4)
            for index, (_, target, wires) in enumerate(edge_targets, 1):
                socket = edge_start + index * pitch
                for label, branch, dashed in wires:
                    host = hosts.get(target.host_choice.currentData()) if label == '相机网线' else None
                    self.draw_wire(cabinet, target, label, socket, branch * separation, dashed, vertical, outward, host)

    @staticmethod
    def has_part(entries, names):
        for _, (name, model, count, _, _) in entries:
            if name in names:
                try:
                    if model == ON_SITE or quantity(count or '0'):
                        return True
                except ShippingError:
                    continue
        return False

    def draw_wire(self, cabinet, target, label, socket, offset, dashed, vertical, outward, host):
        bounds = target.sceneBoundingRect()
        center = bounds.center()
        if vertical:
            start = QPointF(socket + offset, cabinet.bottom() if outward else cabinet.top())
            end = QPointF(center.x() + offset, bounds.top() if outward else bounds.bottom())
            lane = (start.y() + end.y()) / 2 + offset
            elbow1, elbow2 = QPointF(start.x(), lane), QPointF(end.x(), lane)
        else:
            start = QPointF(cabinet.right() if outward else cabinet.left(), socket + offset)
            end = QPointF(bounds.left() if outward else bounds.right(), center.y() + offset)
            lane = (start.x() + end.x()) / 2 + offset
            elbow1, elbow2 = QPointF(lane, start.y()), QPointF(lane, end.y())
        path = QPainterPath(start)
        path.lineTo(elbow1)
        path.lineTo(elbow2)
        path.lineTo(end)
        pen = QPen(QColor(WIRE_COLORS[label]), 2.5)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        network = label == '相机网线'
        unassigned = network and host is None
        if dashed or unassigned:
            pen.setStyle(Qt.PenStyle.DashLine)
        item = QGraphicsPathItem(path)
        item.setPen(pen)
        detail = ''
        if dashed:
            detail = '（现场自备）' if target.kind == 'plc' else f'（缺少{label}）'
        source = host.pc_caption() if host else '未指定工控机' if network else '机柜'
        item.setToolTip(f'{source} → {target.title} · {label}{detail}')
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        item.setZValue(-1)
        self.canvas.scene().addItem(item)
        self.wires.append(item)
        if network:
            tag = host.pc_name if host else '待分配'
            self.network_port_label(item, start, vertical, outward, tag)

    def network_port_label(self, wire, start, vertical, outward, caption):
        tag = QGraphicsRectItem(wire)
        text = QGraphicsSimpleTextItem(caption, tag)
        font = self.font()
        font.setPixelSize(11)
        text.setFont(font)
        text.setText(QFontMetrics(font).elidedText(caption, Qt.TextElideMode.ElideRight, 75))
        text.setBrush(QColor('#245e8d'))
        text.setPos(4, 1)
        text.setToolTip(wire.toolTip())
        tag.setToolTip(wire.toolTip())
        text.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        tag.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        width, height = text.boundingRect().width() + 8, text.boundingRect().height() + 2
        tag.setRect(0, 0, width, height)
        tag.setPen(QPen(QColor('#b5cddd'), 0.8))
        tag.setBrush(QColor('#f8fbff'))
        if vertical:
            tag.setPos(start.x() - width / 2, start.y() + (6 if outward else -height - 6))
        else:
            tag.setPos(start.x() + (6 if outward else -width - 6), start.y() - height - 4)

    def order(self):
        groups, checks = [], []
        host_ids = {pair.number for pair in self.pairs}
        if not self.project_name.text().strip():
            checks.append(Check('请填写项目名称', field=self.project_name))
        if not self.stations:
            checks.append(Check('请添加至少一个工位'))
        for node in (self.cabinet, *self.stations):
            entries = tuple(node.table.values())
            parts = []
            shared = node is self.cabinet
            tab = 1 if shared else None
            if shared:
                cabinet_type = self.cabinet_type.currentText().strip()
                cabinet_model = self.cabinet_model.currentText().strip()
                if not cabinet_type:
                    checks.append(Check('机柜 · 请填写柜体名称', node, field=self.cabinet_type))
                elif ON_SITE in (cabinet_type, cabinet_model):
                    name = '机柜' if cabinet_type == ON_SITE else cabinet_type
                    parts.append(material(name, ON_SITE, '台', remark=cabinet_model if cabinet_type == ON_SITE and cabinet_model != ON_SITE else ''))
                else:
                    parts.append(material(cabinet_type, '' if cabinet_model in UNSPECIFIED_MODELS else cabinet_model, '台', 1))
            elif node.host_choice.currentData() not in host_ids:
                checks.append(Check(f'{node.title} · 请选择对应工控机', node, field=node.host_choice))
            for row, (name, model, amount, unit, remark) in entries:
                try:
                    count = quantity(amount or '0')
                except ShippingError as error:
                    checks.append(Check(f'{node.title} · 第 {row + 1} 行：{error}', node, row, 2, cabinet_tab=tab))
                    continue
                if not count and model != ON_SITE:
                    continue
                if not name:
                    checks.append(Check(f'{node.title} · 第 {row + 1} 行：缺少配件名称', node, row, cabinet_tab=tab))
                    continue
                if shared and (name in PAIRED_NAMES or name in CABINET_TYPES or name == cabinet_type):
                    checks.append(Check(f'机柜 · {name}请在柜体栏或配套框内填写', node, row, cabinet_tab=tab))
                    continue
                if name == '采集卡' and not shared:
                    checks.append(Check(f'{node.title} · 请将采集卡归入对应的工控机配套', node, row))
                    continue
                if not unit or unit == '请核对字典':
                    checks.append(Check(f'{node.title} · {name}：请填写单位', node, row, 3, cabinet_tab=tab))
                if not model and name in {'相机', '镜头', '相机网线', '相机电源线', *LIGHT_CABLE_NAMES}:
                    checks.append(Check(f'{node.title} · {name}：请填写型号或规格', node, row, 1))
                parts.append(material(name, model, unit, count, remark))
            requirements = (('电器板', {'电器板', '电气板'}),) if shared else STATION_REQUIRED
            if node.kind == 'station' and self.has_part(entries, LIGHT_NAMES):
                requirements = (*requirements, ('光源线', LIGHT_CABLE_NAMES))
            for label, names in requirements:
                if not any(part.name in names for part in parts):
                    row = next((index for index, values in entries if values[0] in names), -1)
                    checks.append(Check(f'{node.title} · 缺少{label}', node, row, 2, cabinet_tab=tab))
            groups.append((node.title, tuple(parts)))
            if shared:
                self.add_pair_parts(groups, checks)
        plc_index = 1 + len(self.pairs)
        if self.plc_self.isChecked():
            groups.insert(plc_index, (self.plc.title, (material('PLC 通讯线', unit='根', remark='现场自备'),)))
        else:
            try:
                length = quantity(self.plc_length.text())
                if not length:
                    raise ShippingError('线缆长度须大于 0。')
            except ShippingError:
                length = None
                checks.append(Check('机台 PLC · 请输入有效线缆长度', self.plc, field=self.plc_length))
            cores, needed = self.plc_cores.value(), self.plc_needed.value()
            if needed > cores:
                checks.append(Check(f'机台 PLC · 需要 {needed} 芯，所选仅 {cores} 芯', self.plc, field=self.plc_cores))
            elif not needed:
                checks.append(Check('机台 PLC · 现场需要芯数待确认', self.plc, error=False, field=self.plc_needed))
            if length is not None:
                part = material('PLC 通讯线', f'{cores} 芯 × {quantity_text(length)} m', '根', 1)
                groups.insert(plc_index, (self.plc.title, (part,)))
        return groups, checks

    def add_pair_parts(self, groups, checks):
        for pair in self.pairs:
            group = f'机柜 / {pair.title}'
            parts = []
            for field, name, unit in pair.parts():
                model = pair.text(field)
                is_device = field in (pair.pc, pair.display)
                included = model in {INCLUDED, '自带'}
                if model in UNSPECIFIED_MODELS or (is_device and included):
                    label = '数据线' if field is pair.data else name
                    checks.append(Check(f'{group} · 请确认{label}型号或规格', self.cabinet,
                                        field=field, cabinet_tab=0))
                elif included:
                    parts.append(material(name, unit=unit, remark=INCLUDED))
                else:
                    parts.append(material(name, model, unit, 1, f'设备名称：{pair.pc_name}' if field is pair.pc else ''))
            if len(self.bound_stations(pair)) >= 2:
                model = pair.text(pair.card)
                if model in UNSPECIFIED_MODELS | {INCLUDED, '自带'}:
                    checks.append(Check(f'{pair.pc_name} · 多工位共用，请选择采集卡型号或「{ON_SITE}」',
                                        self.cabinet, field=pair.card, cabinet_tab=0))
                else:
                    parts.append(material('采集卡', model, '张', pair.card_quantity.value(), f'设备名称：{pair.pc_name}'))
            if pair.use_extension.isChecked():
                extensions = []
                for field, name in pair.extension_parts():
                    model = pair.text(field)
                    if model and model not in UNSPECIFIED_MODELS | {INCLUDED, '自带'}:
                        extensions.append(material(name, model, '条', 1))
                    elif model:
                        checks.append(Check(f'{group} · 请填写{name}的规格', self.cabinet, field=field, cabinet_tab=0))
                if not extensions and not any(pair.text(field) for field, _ in pair.extension_parts()):
                    checks.append(Check(f'{group} · 请填写至少一种电源延长线规格', self.cabinet,
                                        field=pair.pc_extension, cabinet_tab=0))
                parts.extend(extensions)
            groups.append((group, tuple(parts)))

    def refresh(self, *_):
        if self.plc is None or self.cabinet is None:
            return
        if self.cabinet.table.fit_all_rows() and self.cabinet_tabs.currentIndex() == 1:
            self.resize_cabinet()
        _, checks = self.order()
        self.check_menu.clear()
        errors = [check for check in checks if check.error]
        notices = [check for check in checks if not check.error]
        for check in (*errors, *notices):
            action = self.check_menu.addAction(('待补齐 · ' if check.error else '待核对 · ') + check.text)
            action.triggered.connect(lambda _, issue=check: self.focus_issue(issue))
        self.check_button.setEnabled(bool(checks))
        pending = f'待补齐 {len(errors)} 项' if errors else '可导出'
        if notices:
            pending += f' · 待核对 {len(notices)} 项'
        self.check_label.setText(f'{len(self.stations)} 个工位   |   {pending}')
        self.message.hide()
        resize = False
        for pair in self.pairs:
            stations = self.bound_stations(pair)
            pair.station_label.setText(f'接入 {len(stations)} 个工位')
            pair.station_label.setToolTip('、'.join(stations))
            required = len(stations) >= 2
            if pair.card_row.isHidden() == required:
                pair.card_row.setVisible(required)
                resize = True
        if resize:
            self.resize_cabinet()
        self.sync_wires()

    def bound_stations(self, pair):
        return [node.title for node in self.stations if node.host_choice.currentData() == pair.number]

    def focus_issue(self, check):
        if check.cabinet_tab is not None:
            self.cabinet_tabs.setCurrentIndex(check.cabinet_tab)
        if check.node is not None:
            self.canvas.focus_node(check.node)
        if check.field is not None:
            check.field.setFocus()
            if check.cabinet_tab == 0:
                self.reveal_cabinet_field(check.field)
        elif check.row >= 0:
            table = check.node.table
            if check.node is self.cabinet:
                rect = table.visualItemRect(table.item(check.row, check.col))
                self.reveal_cabinet_field(table.viewport(), rect)
            table.focus_cell(check.row, check.col, edit=True)

    def draft_state(self):
        return (self.project_name.text(), self.customer.text(), self.plc_self.isChecked(),
                self.plc_cores.value(), self.plc_needed.value(), self.plc_length.text(),
                self.cabinet_type.currentText(), self.cabinet_model.currentText(),
                tuple(pair.draft_state() for pair in self.pairs),
                tuple((node.title, node.host_choice.currentData() if node.host_choice else None,
                       tuple(node.table.values())) for node in (self.cabinet, *self.stations)),
                tuple((node.x(), node.y()) for node in self.nodes()), self.destination)

    def has_unsaved_draft(self):
        """Check the editable content and layout against the last safe states."""
        return self.initial_state is not None and self.draft_state() not in (
            self.initial_state, self.exported_state, self.saved_state)

    def draft_document(self):
        def position(node):
            return [node.x(), node.y()]

        def rows(node):
            return [list(values) for _, values in node.table.values()]

        pairs = []
        for pair in self.pairs:
            item = {key: getattr(pair, key).currentText() for key in
                    ('pc', 'display', 'data', 'card', 'pc_extension', 'display_extension')}
            item.update(number=pair.number, pc_name=pair.pc_name, card_quantity=pair.card_quantity.value(),
                        use_extension=pair.use_extension.isChecked())
            pairs.append(item)
        return {
            'schema': DRAFT_SCHEMA, 'project': self.project_name.text(), 'customer': self.customer.text(),
            'destination': str(self.destination), 'last_export': str(self.last_export or ''),
            'exported': self.draft_state() == self.exported_state,
            'cabinet': {'type': self.cabinet_type.currentText(), 'model': self.cabinet_model.currentText(),
                        'rows': rows(self.cabinet), 'tab': self.cabinet_tabs.currentIndex(), 'pos': position(self.cabinet)},
            'plc': {'self_supplied': self.plc_self.isChecked(), 'cores': self.plc_cores.value(),
                    'needed': self.plc_needed.value(), 'length': self.plc_length.text(), 'pos': position(self.plc)},
            'pairs': pairs,
            'stations': [{'title': node.title, 'host': node.host_choice.currentData(),
                          'rows': rows(node), 'pos': position(node)} for node in self.stations],
        }

    def save_draft_file(self):
        name, _ = QFileDialog.getSaveFileName(self, '保存发货草稿', '发货草稿.json', '草稿文件 (*.json)')
        if not name:
            return
        try:
            write_draft(name, self.draft_document())
        except (OSError, ShippingError) as error:
            self.show_message(f'草稿保存失败 · {error}', True)
            return
        self.saved_state = self.draft_state()
        self.show_message(f'已保存草稿到 {name}')

    def open_draft_file(self):
        name, _ = QFileDialog.getOpenFileName(self, '打开发货草稿', '', '草稿文件 (*.json)')
        if not name:
            return
        try:
            draft = read_draft(name)
        except (OSError, ShippingError) as error:
            self.show_message(f'草稿打开失败 · {error}', True)
            return
        if self.has_unsaved_draft() and QMessageBox.question(
                self, '打开发货草稿', '打开后会替换当前未保存的发货清单。继续吗？',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self.restore_draft(draft)
        self.show_message(f'已打开草稿 {name}')

    def restore_draft(self, draft):
        """Restore a validated draft through the same builders the editor uses."""
        self.reset_canvas()
        self._restoring = True
        try:
            for node in list(self.stations):
                self.canvas.scene().removeItem(node)
                node.proxy.setWidget(None)
                node.body.deleteLater()
            self.stations.clear()
            self.station_number = 0
            self.project_name.setText(draft.get('project', ''))
            self.customer.setText(draft.get('customer', ''))
            if draft.get('destination'):
                self.destination = Path(draft['destination'])
            cabinet, plc = draft['cabinet'], draft['plc']
            self.cabinet_type.setCurrentText(cabinet.get('type', ''))
            self.cabinet_model.setCurrentText(cabinet.get('model', ''))
            self.cabinet.table.set_values(cabinet.get('rows', []))
            self.cabinet_tabs.setCurrentIndex(int(cabinet.get('tab', 0)))
            self.plc_self.setChecked(plc.get('self_supplied', False))
            self.plc_cores.setValue(plc.get('cores', 8))
            self.plc_needed.setValue(plc.get('needed', 0))
            self.plc_length.setText(plc.get('length', ''))
            for index, values in enumerate(draft['pairs']):
                if index:
                    self.add_pair(initial=True)
                pair = self.pairs[index]
                pair.set_identity(values['number'], values['pc_name'])
                for key in ('pc', 'display', 'data', 'card', 'pc_extension', 'display_extension'):
                    getattr(pair, key).setCurrentText(values.get(key, ''))
                pair.card_quantity.setValue(values.get('card_quantity', 1))
                pair.use_extension.setChecked(values.get('use_extension', False))
            self.pair_number = max(pair.number for pair in self.pairs)
            for values in draft['stations']:
                self.add_station(initial=True)
                node = self.stations[-1]
                node.title = values['title']
                node.table.setAccessibleName(node.title + '配件')
                node.host_choice.setAccessibleName(node.title + '对应工控机')
                node.table.set_values(values.get('rows', []))
                node.host_choice.setCurrentIndex(max(0, node.host_choice.findData(values.get('host'))))
        finally:
            self._restoring = False
        self.update_pair_count()
        self.refresh()
        self._moving_nodes = True
        try:
            for node, values in zip(self.nodes(), (cabinet, plc, *draft['stations'])):
                if values.get('pos') is not None:
                    node.setPos(*values['pos'])
        finally:
            self._moving_nodes = False
        self.station_start = max(self.cabinet.sceneBoundingRect().bottom(), self.plc.sceneBoundingRect().bottom()) + 76
        self.sync_wires()
        self.update_bounds()
        self.fit_canvas()
        self.show_destination()
        destination = Path(draft['last_export']) if draft.get('last_export') else None
        self.last_export = destination if destination and destination.is_file() else None
        self.open_output.setVisible(bool(self.last_export))
        self.saved_state = self.draft_state()
        self.exported_state = self.saved_state if draft.get('exported', False) else None

    def unsaved_on_close(self):
        """Keep the existing close confirmation for unexported and unsaved edits."""
        return self.has_unsaved_draft()

    def flush_draft(self):
        """Save a pending draft on close when autosave is available."""
        if self.autosave_enabled:
            self.autosave_timer.stop()
            self.save_autosave()

    def new_order(self):
        if self.has_unsaved_draft():
            answer = QMessageBox.question(self, '新开一单', '清空当前发货草稿并开始新单？')
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.project_name.clear()
        self.customer.clear()
        self.last_export = self.exported_state = self.saved_state = None
        self.open_output.hide()
        self.reset_canvas()

    def choose_directory(self):
        chosen = QFileDialog.getExistingDirectory(self, '选择发货清单导出位置', str(self.destination))
        if chosen:
            self.destination = Path(chosen)
            self.show_destination()

    def show_destination(self):
        name = QFontMetrics(self.path_button.font()).elidedText(str(self.destination), Qt.TextElideMode.ElideMiddle, 250)
        self.path_button.setText('导出到 ' + name)
        self.path_button.setToolTip(str(self.destination))

    def open_directory(self):
        if not self.destination.is_dir():
            self.show_message('导出文件夹尚未创建。导出 Excel 后可以打开。')
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.destination)))

    def export(self):
        groups, checks = self.order()
        first_error = next((check for check in checks if check.error), None)
        if first_error:
            self.focus_issue(first_error)
            self.show_message(first_error.text, True)
            return
        try:
            names = {pair.number: pair.pc_caption() for pair in self.pairs}
            hosts = {node.title: names[node.host_choice.currentData()] for node in self.stations}
            path = export_device_shipping(self.destination, self.project_name.text().strip(),
                                          self.customer.text().strip(), groups, station_hosts=hosts)
        except (OSError, ShippingError) as error:
            self.show_message(f'导出失败 · {error}', True)
            return
        self.last_export = path
        self.exported_state = self.draft_state()
        self.open_output.show()
        self.show_message(f'已导出 {path}')

    def open_last_export(self):
        if self.last_export:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_export)))

    def show_message(self, text, error=False):
        self.message.setProperty('error', error)
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)
        self.message.show()
