"""Import material rows and export a standalone packing workbook."""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from io import BytesIO
import json
import os
from pathlib import Path
from resource_paths import RESOURCE_ROOT
import re
from tempfile import NamedTemporaryFile
from unicodedata import east_asian_width
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.page import PageMargins


class ShippingError(ValueError):
    pass


HEADERS = {
    'name': ('配件名称', '物料名称', '品名', '名称', '设备名称', '物品名称', '产品名称'),
    'model': ('型号', '规格型号', '型号规格', '规格', '物料规格', '物料型号'),
    'unit': ('单位', '计量单位'),
    'plan': ('计划数量', '合计数量', '物料数量', '需求数量', '应发数量', '数量'),
    'shipment': ('本次发货', '本次发货数量', '本次发货数', '发货数量', '实发数量', '本次数量', '实发'),
    'remark': ('备注', '说明', '核对提示'),
}
COLUMNS = ('序号', '配件名称', '型号', '单位', '计划数量', '本次发货', '备注')
ON_SITE = '已存在，不需要发送'
HEADER_SUFFIX = re.compile(r'[（(](?:整数|取整)[）)]$')
DRAFT_SCHEMA = 'vt-shipping-draft/1'
MAX_DRAFT_BYTES = 5_000_000
# Generous bounds: they only stop a damaged or foreign file from building an absurd canvas.
DRAFT_TEXT, DRAFT_ROWS, DRAFT_PAIRS, DRAFT_STATIONS = 2000, 2000, 100, 500


@dataclass(frozen=True)
class Material:
    name: str
    model: str
    unit: str
    planned: Decimal | None
    shipment: Decimal | None
    remark: str

    @property
    def key(self):
        return self.name, self.model, self.unit


@dataclass(frozen=True)
class MaterialSheet:
    name: str
    project: str
    customer: str
    materials: tuple[Material, ...]
    station: str = ''

    @property
    def caption(self):
        return self.station or self.name


@dataclass(frozen=True)
class ShippingProject:
    summary: MaterialSheet
    scopes: tuple[MaterialSheet, ...]
    catalog: dict[str, dict[str, tuple[str, ...]]]
    errors: tuple[str, ...]


def quantity(value):
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ShippingError('数量应为有效数字。') from None
    if not number.is_finite() or not 0 <= number <= 999_999_999:
        raise ShippingError('数量应在 0 至 999,999,999 之间。')
    if number != number.quantize(Decimal('0.000001')):
        raise ShippingError('数量最多支持六位小数。')
    return number


def quantity_text(value):
    if value is None:
        return ''
    return format(value.quantize(Decimal('0.000001')).normalize(), 'f')


def shipping_defaults():
    path = RESOURCE_ROOT / 'assets' / 'shipping-catalog.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    templates = {
        name: tuple(Material(row['name'], row['model'], row['unit'],
                             quantity(row['planned']), quantity(row['shipment']), row['remark'])
                    for row in rows)
        for name, rows in data['templates'].items()
    }
    return data['catalog'], templates


class ShippingLibrary:
    SCOPES = ('cabinet', 'pair', 'station')

    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'VTStudioToolbox' / 'shipping-library.json'
        self.catalog = []
        self.presets = {key: {} for key in self.SCOPES}
        self.error = ''
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data['schema'] != 'vt-shipping-library/1':
                raise ShippingError('配件库文件版本不支持。')
            catalog = data['catalog']
            presets = data['presets']
            if (not isinstance(catalog, list) or
                not all(isinstance(row, list) and len(row) == 3 and all(isinstance(v, str) for v in row) for row in catalog) or
                not isinstance(presets, dict) or not all(isinstance(presets[key], dict) for key in self.SCOPES)):
                raise ShippingError('配件库或预设格式无效。')
            self.catalog = catalog
            self.presets = presets
        except FileNotFoundError:
            pass
        except (OSError, TypeError, KeyError, ValueError) as error:
            self.error = str(error)

    def save(self, *, catalog=None, presets=None):
        if self.error:
            raise ShippingError(f'无法更新现有配件库文件：{self.error}')
        catalog = self.catalog if catalog is None else catalog
        presets = self.presets if presets is None else presets
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent, delete=False) as stream:
                temp = Path(stream.name)
                json.dump({'schema':'vt-shipping-library/1','catalog':catalog,'presets':presets},
                          stream, ensure_ascii=False, indent=2)
            temp.replace(self.path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        self.catalog, self.presets = catalog, presets

    def set_preset(self, scope, name, record):
        scoped = dict(self.presets[scope])
        if record is None:
            scoped.pop(name, None)
        else:
            scoped[name] = record
        self.save(presets={**self.presets, scope: scoped})

    def merged_catalog(self, bundled):
        catalog = {name:{model:list(units) for model, units in models.items()} for name, models in bundled.items()}
        for name, model, unit in self.catalog:
            units = catalog.setdefault(name, {}).setdefault(model, [])
            if unit not in units:
                units.insert(0, unit)
        return catalog


def default_draft_path():
    """The canvas draft that is saved automatically and restored at the next start."""
    return Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'VTStudioToolbox' / 'shipping-draft.json'


def _draft_text(value, label):
    if not isinstance(value, str) or len(value) > DRAFT_TEXT:
        raise ShippingError(f'草稿中的{label}格式无效。')
    return value


def _draft_int(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ShippingError(f'草稿中的{label}超出范围。')
    return value


def _draft_flag(value, label):
    if type(value) is not bool:
        raise ShippingError(f'草稿中的{label}格式无效。')
    return value


def _draft_rows(rows, label):
    if not isinstance(rows, list) or len(rows) > DRAFT_ROWS or not all(
            isinstance(row, list) and len(row) == 5 and all(isinstance(value, str) and len(value) <= DRAFT_TEXT for value in row)
            for row in rows):
        raise ShippingError(f'草稿中「{label}」的配件表格式无效。')
    return rows


def _draft_position(value, label):
    # NaN and infinity fail the comparison as well.
    if value is not None and (not isinstance(value, list) or len(value) != 2 or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= 1_000_000 for v in value)):
        raise ShippingError(f'草稿中「{label}」的位置无效。')
    return value


def validate_draft(data):
    """Check a whole canvas draft before any of it reaches the page, so a bad file changes nothing."""
    if not isinstance(data, dict) or data.get('schema') != DRAFT_SCHEMA:
        raise ShippingError('这不是发货清单草稿，或草稿版本不受支持。')
    for key, label in (('project', '项目名称'), ('customer', '客户'), ('destination', '导出位置'), ('last_export', '导出文件')):
        _draft_text(data.get(key, ''), label)
    _draft_flag(data.get('exported', False), '导出状态')
    cabinet = data.get('cabinet')
    if not isinstance(cabinet, dict):
        raise ShippingError('草稿缺少机柜。')
    _draft_text(cabinet.get('type', ''), '柜体名称')
    _draft_text(cabinet.get('model', ''), '柜体型号')
    _draft_rows(cabinet.get('rows', []), '机柜')
    _draft_position(cabinet.get('pos'), '机柜')
    if cabinet.get('tab', 0) not in (0, 1) or isinstance(cabinet.get('tab', 0), bool):
        raise ShippingError('草稿中的机柜页签无效。')
    pairs = data.get('pairs')
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= DRAFT_PAIRS:
        raise ShippingError('草稿中的工控机配套数量无效。')
    numbers, names = set(), set()
    for pair in pairs:
        if not isinstance(pair, dict):
            raise ShippingError('草稿中的工控机配套格式无效。')
        number = _draft_int(pair.get('number'), '配套编号', 1, 9999)
        name = _draft_text(pair.get('pc_name'), '工控机名称').strip()
        if not name or number in numbers or name.casefold() in names:
            raise ShippingError('草稿中的工控机编号或名称为空或重复。')
        numbers.add(number)
        names.add(name.casefold())
        for key in ('pc', 'display', 'data', 'card', 'pc_extension', 'display_extension'):
            _draft_text(pair.get(key, ''), '工控机配套')
        _draft_int(pair.get('card_quantity', 1), '采集卡数量', 1, 999)
        _draft_flag(pair.get('use_extension', False), '电源延长线选项')
    plc = data.get('plc')
    if not isinstance(plc, dict):
        raise ShippingError('草稿缺少机台 PLC。')
    _draft_flag(plc.get('self_supplied', False), 'PLC 通讯线来源')
    _draft_int(plc.get('cores', 8), 'PLC 发货芯数', 1, 128)
    _draft_int(plc.get('needed', 0), 'PLC 现场需要芯数', 0, 128)
    _draft_text(plc.get('length', ''), 'PLC 线缆长度')
    _draft_position(plc.get('pos'), '机台 PLC')
    stations = data.get('stations')
    if not isinstance(stations, list) or len(stations) > DRAFT_STATIONS:
        raise ShippingError('草稿中的工位数量无效。')
    titles = {'机柜', '机台 PLC'}
    for station in stations:
        if not isinstance(station, dict):
            raise ShippingError('草稿中的工位格式无效。')
        title = _draft_text(station.get('title'), '工位名称').strip()
        if not title or title in titles or title.startswith('机柜 / 配套 '):
            raise ShippingError('草稿中的工位名称为空或重复。')
        titles.add(title)
        host = station.get('host')
        if host is not None and type(host) is not int:
            raise ShippingError(f'草稿中「{title}」的对应工控机无效。')
        _draft_rows(station.get('rows', []), title)
        _draft_position(station.get('pos'), title)
    return data


def read_draft(path):
    path = Path(path)
    if path.stat().st_size > MAX_DRAFT_BYTES:
        raise ShippingError('草稿文件超过 5 MB。')
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ShippingError('草稿文件不是有效的 JSON。') from error
    return validate_draft(data)


def write_draft(path, data):
    """Replace the file in one step, so an interrupted save leaves the previous draft intact."""
    validate_draft(data)
    encoded = json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8')
    if len(encoded) > MAX_DRAFT_BYTES:
        raise ShippingError('草稿文件超过 5 MB。')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False, suffix='.tmp') as stream:
            temp = Path(stream.name)
            stream.write(encoded)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return path


def _header_fields(row):
    normalized = [HEADER_SUFFIX.sub('', ''.join(str(value).split())) for value in row]
    return {key: next(index for index, label in enumerate(normalized) if label in labels)
            for key, labels in HEADERS.items() if any(label in labels for label in normalized)}


def _read_sheet(sheet):
    fields = {}
    project = customer = ''
    materials = []
    for row_number, row in enumerate(sheet.iter_rows(max_col=64, values_only=True), 1):
        if not fields:
            for index, value in enumerate(row[:-1]):
                if value in ('项目名称', '项目') and row[index + 1]:
                    project = str(row[index + 1])
                if value == '客户' and row[index + 1]:
                    customer = str(row[index + 1])
            candidates = _header_fields(row)
            if 'name' in candidates and ('model' in candidates or 'unit' in candidates) and ({'plan', 'shipment'} & candidates.keys()):
                fields = candidates
            if not fields and row_number >= 50:
                return None
            continue
        if row_number > 5050:
            raise ShippingError('单个工作表最多支持约 5000 行物料。')

        def value(key):
            return row[fields[key]] if key in fields else None

        name = str(value('name') or '').strip()
        if not name or name in ('合计', '总计', '小计') or name in HEADERS['name']:
            continue
        model = str(value('model') or '').strip()
        unit = str(value('unit') or '').strip()
        planned, shipped = value('plan'), value('shipment')
        if all(v in (None, '') for v in (planned, shipped)) and not unit and not model:
            continue
        try:
            planned = quantity(planned) if planned not in (None, '') else None
            shipped = quantity(shipped) if shipped not in (None, '') else planned
        except ShippingError as error:
            raise ShippingError(f'第 {row_number} 行数量无法读取。{error}') from error
        materials.append(Material(name, model, unit, planned, shipped, str(value('remark') or '')))
    return MaterialSheet(sheet.title, project, customer, tuple(materials)) if materials else None


def _read_stations(sheet, summary):
    rows = sheet.iter_rows(max_col=64, values_only=True)
    for index, row in enumerate(rows, 1):
        headers = {str(value).strip(): column for column, value in enumerate(row) if value}
        required = {'工位名称', '配件名称', '型号', '单位', '有效计划', '有效发货'}
        if required <= headers.keys():
            break
        if index >= 50:
            return []
    else:
        return []

    stations = {}
    for index, row in enumerate(rows, index + 1):
        if index > 5050:
            raise ShippingError('工位明细超过 5000 行。')

        def text(key):
            return str(row[headers[key]] or '').strip() if key in headers else ''

        station, name = text('工位名称'), text('配件名称')
        if not station or not name:
            continue
        try:
            planned, shipped = (quantity(row[headers[field]]) for field in ('有效计划', '有效发货'))
        except ShippingError as error:
            raise ShippingError(f'工位明细第 {index} 行未能读取有效数量，请重算并保存原表。') from error
        if planned == shipped == 0:
            continue
        notes = '；'.join(dict.fromkeys(text(field) for field in ('备注', '录入提示') if text(field)))
        material = Material(name, text('型号'), text('单位'), planned, shipped, notes)
        stations.setdefault(station, []).append(material)
    return [MaterialSheet(sheet.title, summary.project, summary.customer, tuple(items), station)
            for station, items in stations.items()]


def combine_materials(materials, round_up=False):
    """Keep blanks distinct from zero, and combine before rounding template quantities."""
    totals = {}
    for material in materials:
        planned, shipped, remarks = totals.get(material.key, (None, None, {}))
        if material.planned is not None:
            planned = (planned or Decimal(0)) + material.planned
        if material.shipment is not None:
            shipped = (shipped or Decimal(0)) + material.shipment
        remarks.update(dict.fromkeys(note for note in material.remark.split('；') if note))
        totals[material.key] = planned, shipped, remarks
    return tuple(Material(*key,
                          planned.to_integral_value(rounding=ROUND_CEILING) if round_up and planned is not None else planned,
                          shipped.to_integral_value(rounding=ROUND_CEILING) if round_up and shipped is not None else shipped,
                          '；'.join(remarks))
                 for key, (planned, shipped, remarks) in totals.items())


def _catalog(workbook, scopes):
    catalog = {}

    def add(name, model, unit):
        if name:
            units = catalog.setdefault(name, {}).setdefault(model, {})
            if unit:
                units[unit] = None

    if '项目配置' in workbook.sheetnames:
        config = workbook['项目配置']
        units = {str(name).strip(): str(unit).strip() if unit else ''
                 for name, unit in config.iter_rows(min_row=93, max_row=360, max_col=2, values_only=True) if name}
        rows = iter(config.iter_rows(min_row=52, max_row=82, min_col=8, max_col=53, values_only=True))
        names = next(rows, ())
        for row in rows:
            for name, model in zip(names, row):
                if name and model not in (None, ''):
                    name = str(name).strip()
                    add(name, str(model).strip(), units.get(name, ''))
        for name, unit in units.items():
            if name not in catalog:
                add(name, '', unit)
    for scope in scopes:
        for material in scope.materials:
            add(material.name, material.model, material.unit)
    return {name: {model: tuple(units) for model, units in models.items()} for name, models in catalog.items()}


def read_shipping_source(path):
    path = Path(path)
    if path.suffix.lower() != '.xlsx':
        raise ShippingError('请选择 .xlsx 格式的发货清单。')
    if path.stat().st_size > 25_000_000:
        raise ShippingError('工作簿超过 25 MB。')
    try:
        workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError, ValueError) as error:
        raise ShippingError('无法读取这份 Excel 工作簿。') from error
    sheets = []
    stations = []
    errors = []
    try:
        summary = None
        if '物料汇总' in workbook.sheetnames:
            try:
                summary = _read_sheet(workbook['物料汇总'])
            except ShippingError as error:
                raise ShippingError(f'物料汇总 · {error}') from error
            if summary:
                sheets.append(summary)
            elif '工位配置清单' in workbook.sheetnames:
                raise ShippingError('物料汇总缺少可读取结果，请用 Excel 或 WPS 重算并保存整份工作簿。')
        for sheet in workbook.worksheets:
            if sheet.sheet_state != 'visible':
                continue
            try:
                if summary and sheet.title in ('物料汇总', '发货清单', '项目配置'):
                    continue
                if summary and sheet.title == '工位配置清单':
                    stations = _read_stations(sheet, summary)
                    continue
                found = _read_sheet(sheet)
                if found:
                    sheets.append(found)
            except ShippingError as error:
                errors.append(f'{sheet.title} · {error}')
        if not sheets:
            raise ShippingError('；'.join(errors) or '未找到含配件名称、型号或单位，以及数量的物料表。若表格使用公式，请先在 Excel 或 WPS 重算并保存。')
        scopes = tuple(stations or sheets)
        return ShippingProject(sheets[0], scopes, _catalog(workbook, [*scopes, sheets[0]]), tuple(errors))
    finally:
        workbook.close()


def _write_cells(sheet, row, values):
    for column, value in enumerate(values, 1):
        cell = sheet.cell(row, column, value)
        if isinstance(value, str):
            cell.data_type = 's'


def _text_width(text):
    return sum(2 if east_asian_width(character) in 'WFA' else 1 for character in text)


def export_shipping(directory, source_name, source_sheet, selected):
    if not selected:
        raise ShippingError('请选择至少一项要发货的物料。')
    rows = []
    for index, (material, raw_amount) in enumerate(selected, 1):
        amount = quantity(raw_amount)
        if amount <= 0:
            raise ShippingError(f'请填写大于 0 的本次发货数量 · {material.name}')
        rows.append((index, material.name, material.model, material.unit, material.planned, amount, material.remark))

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = '发货清单'
    _write_cells(sheet, 1, ('发货清单',))
    sheet.merge_cells('A1:G1')
    sheet['A1'].font = Font(name='微软雅黑', size=18, bold=True, color='172332')
    _write_cells(sheet, 2, ('项目', source_sheet.project or Path(source_name).stem, None, None, '日期', date.today()))
    sheet.merge_cells('B2:D2')
    scope = f'{Path(source_name).name} / {source_sheet.name}'
    if source_sheet.station:
        scope += ' / ' + source_sheet.station
    _write_cells(sheet, 3, ('来源', scope, None, None, '客户', source_sheet.customer))
    sheet.merge_cells('B3:D3')
    sheet.merge_cells('F3:G3')
    sheet['F2'].number_format = 'yyyy-mm-dd'
    _write_cells(sheet, 5, COLUMNS)
    for index, row in enumerate(rows, 6):
        _write_cells(sheet, index, row)
        for column in ('E', 'F'):
            cell = sheet[f'{column}{index}']
            if cell.value is not None:
                cell.number_format = '0' if cell.value == int(cell.value) else '0.######'
    last_row = 5 + len(rows)
    widths = (8, 25, 37, 13, 13, 13, 26)
    for index in range(5, last_row + 1):
        lines = 1
        for cell in sheet[index]:
            cell.font = Font(name='微软雅黑', size=10, bold=index == 5, color='FFFFFF' if index == 5 else '263548')
            cell.alignment = Alignment(vertical='center', wrap_text=True, horizontal='center' if cell.column in (1, 4) else None)
            cell.fill = PatternFill('solid', fgColor='26384D' if index == 5 else 'F0F3F7' if index % 2 == 0 else 'FFFFFF')
            if isinstance(cell.value, str):
                usable = widths[cell.column - 1] - 2
                wrapped = sum(max(1, (_text_width(part) + usable - 1) // usable) for part in cell.value.split('\n'))
                lines = max(lines, wrapped)
        sheet.row_dimensions[index].height = min(405, max(22, 15 * lines + 4))
    sheet.row_dimensions[1].height = 30
    for col, width in zip('ABCDEFG', widths):
        sheet.column_dimensions[col].width = width
    sheet.freeze_panes = 'E6'
    sheet.auto_filter.ref = f'A5:G{last_row}'
    sheet.sheet_view.showGridLines = False
    sheet.print_title_rows = '1:5'
    sheet.print_area = f'A1:G{last_row}'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = sheet.ORIENTATION_LANDSCAPE
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.page_margins = PageMargins(left=.3, right=.3, top=.4, bottom=.4, header=.2, footer=.2)

    return _save_workbook(workbook, directory, source_sheet.project or Path(source_name).stem)


def export_device_shipping(directory, project, customer, groups, *, station_hosts=None):
    """Keep equipment ownership in the packing list and combine shipped quantities for picking."""
    workbook = Workbook()
    detail = workbook.active
    detail.title = '发货明细'
    summary = workbook.create_sheet('备料汇总')
    rows = []
    shipped = []
    for group, materials in groups:
        for material in materials:
            existing = material.model == ON_SITE
            amount = 0 if existing else material.shipment
            if amount > 0:
                shipped.append(material)
            elif not existing and material.remark not in {'现场自备', '随设备配套'}:
                continue
            note = '；'.join(filter(None, (ON_SITE, material.remark))) if existing else material.remark
            row = (len(rows) + 1, group, material.name, '' if existing else material.model,
                   material.unit, amount, note)
            rows.append(row if station_hosts is None else (*row, station_hosts.get(group, '')))
    if not rows:
        raise ShippingError('请填写至少一项要发货的物料。')
    totals = combine_materials(shipped)
    headers = ('序号', '设备归属', '配件名称', '型号 / 规格', '单位', '本次发货', '备注')
    widths = (8, 21, 28, 37, 11, 13, 35)
    if station_hosts is not None:
        headers += ('对应工控机',)
        widths += (30,)
    _write_device_sheet(detail, project, customer, headers, widths, rows, 6)
    _write_device_sheet(summary, project, customer,
                        ('序号', '配件名称', '型号 / 规格', '单位', '备料数量'),
                        (8, 33, 41, 12, 15),
                        [(index, item.name, item.model, item.unit, item.shipment)
                         for index, item in enumerate(totals, 1)], 5)
    return _save_workbook(workbook, directory, project)


def _write_device_sheet(sheet, project, customer, headers, widths, rows, quantity_column):
    last_col = get_column_letter(len(headers))
    _write_cells(sheet, 1, (sheet.title,))
    sheet.merge_cells(f'A1:{last_col}1')
    sheet['A1'].font = Font(name='微软雅黑', size=18, bold=True, color='172332')
    sheet.row_dimensions[1].height = 32
    _write_cells(sheet, 2, ('项目', project, None, '客户', customer))
    sheet.merge_cells('B2:C2')
    _write_cells(sheet, 3, ('日期', date.today()))
    sheet['B3'].number_format = 'yyyy-mm-dd'
    _write_cells(sheet, 5, headers)
    for row_number, row in enumerate(rows, 6):
        _write_cells(sheet, row_number, row)
        sheet.cell(row_number, quantity_column).number_format = '0.######' if row[quantity_column - 1] % 1 else '0'
    last_row = 5 + len(rows)
    for row in sheet.iter_rows(min_row=5, max_row=last_row):
        is_header = row[0].row == 5
        lines = 1
        for cell, width in zip(row, widths):
            cell.font = Font(name='微软雅黑', size=10, bold=is_header, color='FFFFFF' if is_header else '263548')
            cell.fill = PatternFill('solid', fgColor='26384D' if is_header else 'F0F3F7' if cell.row % 2 == 0 else 'FFFFFF')
            cell.alignment = Alignment(wrap_text=True, vertical='center',
                                       horizontal='center' if cell.column in {1, quantity_column - 1, quantity_column} else None)
            if isinstance(cell.value, str):
                usable = width - 2
                lines = max(lines, sum(max(1, (_text_width(part) + usable - 1) // usable)
                                       for part in cell.value.split('\n')))
        sheet.row_dimensions[row[0].row].height = min(405, max(23, 15 * lines + 4))
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = 'B6'
    sheet.auto_filter.ref = f'A5:{last_col}{last_row}'
    sheet.sheet_view.showGridLines = False
    sheet.print_title_rows = '1:5'
    sheet.print_area = f'A1:{last_col}{last_row}'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = sheet.ORIENTATION_LANDSCAPE
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.page_margins = PageMargins(left=.3, right=.3, top=.4, bottom=.4, header=.2, footer=.2)


def _save_workbook(workbook, directory, project):
    buffer = BytesIO()
    workbook.save(buffer)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    project = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', ' ', project).strip(' .')[:60]
    name = f'{project or "项目"}_发货清单_{datetime.now():%Y%m%d_%H%M%S_%f}'
    path = directory / (name + '.xlsx')
    with path.open('xb') as output:
        try:
            output.write(buffer.getbuffer())
        except OSError:
            output.close()
            path.unlink(missing_ok=True)
            raise
    return path
