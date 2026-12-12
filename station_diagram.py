"""Mechanical layout for the station sketch. Coordinates and sizes are in mm."""
from dataclasses import asdict, dataclass, fields
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

SCHEMA = 'vt-station-diagram/1'
MAX_PARTS = 100
MAX_COORD = 10_000
MAX_SIZE = 5_000
MAX_FILE_BYTES = 500_000
MODEL_ID_PATTERN = re.compile(r'[a-z0-9][a-z0-9.-]{0,63}')

# Layout defaults are schematic sizes. Replace them with field measurements.
PARTS = {
    'camera': ('相机', (62, 62, 100), (0, 0, 280)),
    'bar': ('条形光源', (30, 200, 28), (-95, 0, 125)),
    'ring': ('环形光源', (105, 105, 24), (0, 0, 135)),
    'backlight': ('背光源', (160, 200, 25), (0, 0, -55)),
    'material': ('产品 / 料带', (400, 200, 6), (0, 0, 0)),
    'roller': ('滚筒', (55, 260, 55), (185, 0, -58)),
    'mount': ('安装支架', (35, 45, 180), (155, 120, 10)),
    'guide': ('光杆', (20, 400, 20), (155, 120, 180)),
    'base': ('安装底座', (420, 300, 20), (0, 0, -10)),
}
OPTICAL = frozenset(('camera', 'bar', 'ring', 'backlight'))
VIEW_LABELS = {'side': '侧视 X/Z', 'top': '俯视 X/Y', 'axon': '立体示意'}


class DiagramError(ValueError):
    pass


@dataclass(frozen=True)
class Part:
    id: str
    kind: str
    name: str
    x: float
    y: float
    z: float
    length: float
    width: float
    height: float
    yaw: float = 0
    tilt: float = 0
    model_id: str | None = None
    roll: float = 0
    cad_file: str | None = None
    cad_config: str = ''


@dataclass(frozen=True)
class Mate:
    child: str
    child_port: str
    parent: str
    parent_port: str


@dataclass(frozen=True)
class FocusTarget:
    """Offset on the product's upper face, or XY on the Z=0 datum when surface_id is None."""
    surface_id: str | None
    u: float
    v: float


@dataclass(frozen=True)
class Diagram:
    title: str
    parts: tuple[Part, ...] = ()
    mates: tuple[Mate, ...] = ()
    focus: FocusTarget | None = None
    focus_locked: tuple[str, ...] = ()


def make_part(kind, name=None, origin=None, *, tilt=0, yaw=0):
    title, size, default_origin = PARTS[kind]
    return Part(uuid4().hex, kind, name or title, *(origin or default_origin), *size, yaw, tilt)


def sample_diagram():
    return Diagram('线扫检测工位 · 布置示例', (
        make_part('material', '产品 / 料带'),
        make_part('roller', '进料滚筒', (-190, 0, -58)),
        make_part('roller', '出料滚筒'),
        make_part('mount', '相机支架', (155, 132, 100)),
        make_part('bar', '前侧条光', (-92, 0, 117), tilt=38),
        make_part('bar', '后侧条光', (92, 0, 117), tilt=38, yaw=180),
        make_part('camera', '线扫相机'),
    ))


def _valid_text(value, limit):
    return (isinstance(value, str) and 1 <= len(value.strip()) <= limit
            and len(value) <= limit and value.isprintable())


def validate_diagram(diagram):
    if not _valid_text(diagram.title, 80):
        raise DiagramError('工位名称应为 1～80 个可显示字符。')
    if len(diagram.parts) > MAX_PARTS:
        raise DiagramError(f'每张工位图最多 {MAX_PARTS} 个部件。')
    ids = set()
    for part in diagram.parts:
        if not _valid_text(part.id, 64) or part.id in ids:
            raise DiagramError('工位图中存在重复或无效的部件编号。')
        ids.add(part.id)
        if not isinstance(part.kind, str) or part.kind not in PARTS or not _valid_text(part.name, 48):
            raise DiagramError('工位图中存在无效的部件类型或名称。')
        limits = [(v, -MAX_COORD, MAX_COORD) for v in (part.x, part.y, part.z)]
        limits += [(v, 1, MAX_SIZE) for v in (part.length, part.width, part.height)]
        if part.model_id is not None and (
                not isinstance(part.model_id, str) or not MODEL_ID_PATTERN.fullmatch(part.model_id)):
            raise DiagramError(f'部件「{part.name}」的模型编号无效。')
        if part.cad_file is not None and (
                not _valid_text(part.cad_file, 4096) or not Path(part.cad_file).is_absolute()
                or Path(part.cad_file).suffix.lower() not in ('.sldprt', '.sldasm')
                or not part.model_id or not part.model_id.startswith('local.')
                or not _valid_text(part.cad_config, 255)):
            raise DiagramError(f'部件「{part.name}」的 SolidWorks 来源无效。')
        # CAD components can also face upward, as the lower light does in the CV1 assembly.
        tilt_limit = 180 if part.model_id else 90
        limits += [(part.yaw, -180, 180), (part.tilt, -tilt_limit, tilt_limit), (part.roll, -180, 180)]
        if not all(type(v) in (int, float) and low <= v <= high for v, low, high in limits):
            raise DiagramError(f'部件「{part.name}」的尺寸、位置或角度超出输入范围。')
    parents = {}
    for mate in diagram.mates:
        if (not all(_valid_text(value, 64) for value in (mate.child, mate.parent, mate.child_port, mate.parent_port))
                or mate.child not in ids or mate.parent not in ids or mate.child in parents):
            raise DiagramError('工位图包含无效或重复的配合。')
        parents[mate.child] = mate.parent
    for child in parents:
        visited = set()
        while child in parents:
            if child in visited:
                raise DiagramError('配合形成循环，请解除其中一项配合。')
            visited.add(child)
            child = parents[child]
    if diagram.focus is not None:
        focus = diagram.focus
        surfaces = {part.id for part in diagram.parts if part.kind == 'material'}
        if (not isinstance(focus, FocusTarget) or
                (focus.surface_id is not None and
                 (not _valid_text(focus.surface_id, 64) or focus.surface_id not in surfaces)) or
                not all(type(v) in (int, float) and abs(v) <= MAX_COORD for v in (focus.u, focus.v))):
            raise DiagramError('共同焦点的参考料面或坐标无效。')
    optics = {part.id for part in diagram.parts if part.kind in OPTICAL}
    locked = diagram.focus_locked
    if (any(not isinstance(ident, str) or ident not in optics for ident in locked)
            or len(set(locked)) != len(locked) or (locked and diagram.focus is None)):
        raise DiagramError('工位图包含无效的焦点锁定记录。')
    return diagram


def load_diagram(path):
    with Path(path).open('rb') as stream:
        encoded = stream.read(MAX_FILE_BYTES + 1)
    if len(encoded) > MAX_FILE_BYTES:
        raise DiagramError('工位图文件过大。')
    try:
        data = json.loads(encoded.decode('utf-8-sig'))
        if not isinstance(data, dict) or data.get('schema') != SCHEMA or not isinstance(data.get('parts'), list):
            raise DiagramError('请选择工位示意图 JSON 文件。')
        if len(data['parts']) > MAX_PARTS:
            raise DiagramError(f'每张工位图最多 {MAX_PARTS} 个部件。')
        keys = {field.name for field in fields(Part)}
        required = keys - {'model_id', 'roll', 'cad_file', 'cad_config'}
        if any(not isinstance(row, dict) or not required <= row.keys() <= keys for row in data['parts']):
            raise DiagramError('工位图包含不完整的部件数据。')
        mate_rows = data.get('mates', [])
        mate_keys = {field.name for field in fields(Mate)}
        if (not isinstance(mate_rows, list) or len(mate_rows) > len(data['parts']) or
                any(not isinstance(row, dict) or row.keys() != mate_keys for row in mate_rows)):
            raise DiagramError('工位图包含不完整的配合数据。')
        focus = None
        if 'focus' in data:
            row = data['focus']
            if not isinstance(row, dict) or row.keys() != {'surface_id', 'u', 'v'}:
                raise DiagramError('工位图包含不完整的共同焦点。')
            focus = FocusTarget(**row)
        locked = data.get('focus_locked', [])
        if not isinstance(locked, list) or len(locked) > MAX_PARTS:
            raise DiagramError('工位图包含无效的焦点锁定记录。')
        return validate_diagram(Diagram(data.get('title'), tuple(Part(**row) for row in data['parts']),
                                        tuple(Mate(**row) for row in mate_rows), focus, tuple(locked)))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise DiagramError('工位图文件不是有效的 JSON。') from error


def save_diagram(path, diagram):
    validate_diagram(diagram)
    data = {'schema': SCHEMA, **asdict(diagram)}
    for row in data['parts']:
        if row['model_id'] is None:
            del row['model_id']
        if row['roll'] == 0:
            del row['roll']
        if row['cad_file'] is None:
            del row['cad_file']
            del row['cad_config']
    if not data['mates']:
        del data['mates']
    if diagram.focus is None:
        del data['focus']
    if not diagram.focus_locked:
        del data['focus_locked']
    temporary = None
    try:
        with NamedTemporaryFile('w', encoding='utf-8', dir=Path(path).parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def project(point, view):
    x, y, z = point
    if view == 'side':
        return x, -z
    if view == 'top':
        return x, y
    return 0.86*x - 0.68*y, 0.43*x + 0.56*y - z


def unproject(point, view, origin):
    """Drag in the displayed plane and preserve the coordinate orthogonal to it."""
    u, v = point
    if view == 'side':
        return u, origin[1], -v
    if view == 'top':
        return u, v, origin[2]
    z = origin[2]
    determinant = 0.86*0.56 + 0.68*0.43
    return (0.56*u + 0.68*(v+z))/determinant, (-0.43*u + 0.86*(v+z))/determinant, z


def rotate_point(u, v, w, yaw, tilt, roll=0):
    """Rotate body coordinates about the mounting reference; +w opposes the optical axis."""
    yaw, tilt, roll = map(math.radians, (yaw, tilt, roll))
    v, w = v*math.cos(roll) - w*math.sin(roll), v*math.sin(roll) + w*math.cos(roll)
    longitudinal = u*math.cos(tilt) - w*math.sin(tilt)
    return (longitudinal*math.cos(yaw) - v*math.sin(yaw),
            longitudinal*math.sin(yaw) + v*math.cos(yaw),
            u*math.sin(tilt) + w*math.cos(tilt))


def local_point(part, u, v, w):
    x, y, z = rotate_point(u, v, w, part.yaw, part.tilt, part.roll)
    return part.x+x, part.y+y, part.z+z


def aiming(part, surface=None):
    """Return the optical-axis hit and along-axis distance on the chosen product top face."""
    if part.kind not in OPTICAL:
        return None
    origin = part.x, part.y, part.z
    forward = -1 if part.kind != 'backlight' else 1
    tip = local_point(part, 0, 0, forward)
    direction = tuple(b - a for a, b in zip(origin, tip))
    normal = (0, 0, 1) if surface is None else rotate_point(0, 0, 1, surface.yaw, surface.tilt, surface.roll)
    reference = (0, 0, 0) if surface is None else (surface.x, surface.y, surface.z)
    height = sum((a-b)*n for a, b, n in zip(origin, reference, normal))
    toward_surface = sum(d*n for d, n in zip(direction, normal))
    if abs(toward_surface) < 1e-8 or height*toward_surface >= 0:
        return None
    distance = -height / toward_surface
    point = tuple(a + d*distance for a, d in zip(origin, direction))
    return point, distance


def optical_angle(part, surface=None):
    """Angle to the perpendicular on either side of the reference surface."""
    direction = rotate_point(0, 0, 1, part.yaw, part.tilt, part.roll)
    normal = ((0, 0, 1) if surface is None else
              rotate_point(0, 0, 1, surface.yaw, surface.tilt, surface.roll))
    cosine = abs(sum(d*n for d, n in zip(direction, normal)))
    return math.degrees(math.acos(min(1., cosine)))
