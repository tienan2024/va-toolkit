"""Load the local SolidWorks-derived display library for the station editor."""
from dataclasses import dataclass, replace
from functools import lru_cache
import gzip
import json
import math
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

import numpy as np

from station_diagram import Diagram, DiagramError, Mate, PARTS, make_part, validate_diagram
from station_mates import Port, check_mates, move_assembly

from engine import VERSION
from model_library import BUNDLED, current_source, storage

# Optional private assemblies live alongside the app, outside the signed download.
MOUNTED_LIGHTS = BUNDLED / 'mounted-lights.zip'
MOUNT_PREFIX = 'extra.mounted.'
ORIGINAL_LIGHTS = (MOUNT_PREFIX+'sx-s225-3d-ct', MOUNT_PREFIX+'sx-s450-3d-ct2')
BAR_PREFIX = 'extra.cv1.sx-t30-'

# The stock meshes use the rear connector as Z=0. The optical plane is
# 85 mm from the back of the housing, 2.5 mm inside the front lip.
_WINDOW_Z = {'sx-s150-3d-ct': 99.2, 'sx-s225-3d-ct': 99.2,
             'sx-s450-3d-ct2': 99.7, 'sx-s525-3d-ct2': 99.7}


def line_light_frame(key):
    """Stock to optical coordinates, row vectors, mm. Keep the +Y shaft axis."""
    if not key or not key.startswith('extra.'):
        return None
    name = key.removeprefix(MOUNT_PREFIX) if key.startswith(MOUNT_PREFIX) else key.removeprefix('extra.')
    if name in _WINDOW_Z:
        return np.diag([-1., 1., -1.]), np.array([0., 0., _WINDOW_Z[name]])


def _optical_model(key, model):
    frame = line_light_frame(key)
    if frame is None:
        return model
    rotation, origin = frame
    surfaces = []
    for color, mesh in model.surfaces:
        points = (mesh @ rotation + origin).astype(np.float32)
        # Distinguish the recessed glass from the painted metal housing.
        glass = (np.abs(points[:, :, 2]).max(axis=1) < .001) & (np.ptp(points[:, :, 1], axis=1) > 100)
        for shade, triangles in ((color, points[~glass]), ('#ffe3a0', points[glass])):
            if len(triangles):
                triangles.setflags(write=False)
                surfaces.append((shade, triangles))
    ports = {name: replace(port, point=tuple((port.point @ rotation + origin).round(4)),
                           axis=tuple(port.axis @ rotation)) for name, port in model.ports.items()}
    return replace(model, surfaces=tuple(surfaces), ports=ports)


def restore_light_mates(diagram, models):
    """Reuse the saved shaft position and tilt only for verified rear-datum drawings."""
    try:
        check_mates(diagram, models)
        return diagram
    except DiagramError:
        attached = {m.child for m in diagram.mates if m.child_port == 'clamp'}
        lights = [p for p in diagram.parts if p.id in attached and line_light_frame(p.model_id)]
        if not lights:
            raise
        legacy = models.copy()
        for part in lights:
            model = models[part.model_id]
            if 'clamp' not in model.ports:
                raise
            turn, offset = line_light_frame(part.model_id)
            port = model.ports['clamp']
            old = replace(port, point=tuple((port.point - offset) @ turn.T))
            legacy[part.model_id] = replace(model, ports={**model.ports, 'clamp': old})
        check_mates(diagram, legacy)
    for part in lights:
        diagram = move_assembly(diagram, part, models)
    check_mates(diagram, models)
    return diagram


def bar_offset(key):
    # T30-640's connector shifts its bounding-box centre by 11.625 mm.
    return np.array([-11.625 if key.endswith('-640') else 0., 0., -1.2])


def cv1_bars(models):
    reference = models.get('cv1.light')
    if not reference or 'clamp' not in reference.ports:
        return {}
    bracket = [(color, mesh) for color, mesh in reference.surfaces
               if mesh[:, :, 2].max() > 50 and np.ptp(mesh[:, :, 1]) < 51]
    if not bracket:
        return {}
    result = {}
    for key, model in models.items():
        if not key.startswith('extra.sx-t30-') or model.category != '条形光':
            continue
        ident = BAR_PREFIX + key.rsplit('-', 1)[1]
        if key == 'extra.sx-t30-300':
            result[ident] = replace(reference, label='SX-T30-300', category=model.category)
            continue
        surfaces = []
        for color, mesh in model.surfaces:
            shifted = mesh + bar_offset(key).astype('float32')
            shifted.setflags(write=False)
            surfaces.append((color, shifted))
        surfaces.extend(bracket)
        size = tuple(np.ptp(np.concatenate([m for _, m in surfaces]), axis=(0, 1)).astype(float).round(3).tolist())
        result[ident] = replace(model, label=Path(model.source).stem, size=size, surfaces=tuple(surfaces),
                                ports=reference.ports, source=model.source+' · CV1 条光支架')
    return result

# Pin the source for this process. Another instance may install a newer
# library while a SolidWorks export still depends on these exact files.
_source = None


def active_source():
    global _source
    if _source is None:
        _source = current_source(storage(), VERSION)
    return _source


def use_source(source):
    global _source
    _source = source


MAX_CATALOG_BYTES = 8_000_000
MAX_MODEL_TRIANGLES = 32_000


@dataclass(frozen=True, eq=False)
class CadModel:
    label: str
    source: str
    kind: str
    size: tuple[float, float, float]
    background: bool
    surfaces: tuple[tuple[str, np.ndarray], ...]
    ports: dict[str, Port]
    category: str = ''
    reference_mount: bool = False


@dataclass(frozen=True)
class CadLibrary:
    models: dict[str, CadModel]
    sample: Diagram

    def palette_models(self):
        # Preserve the original IDs and dimensions for drawings saved with bare lights.
        for key, model in self.models.items():
            if key.startswith('extra.sx-t30-') and 'extra.cv1.' + key[6:] in self.models:
                continue
            if key.startswith('extra.sx-') and model.category == '线光':
                mounted = self.models.get(MOUNT_PREFIX + key[6:])
                if mounted and mounted.category in ('线光', '特殊光源装配'):
                    continue
            if key.startswith(MOUNT_PREFIX) and model.category not in ('特殊光源装配', '线光'):
                continue
            yield key, model

    def original_lights(self):
        return Diagram('线光原装配 · S225 与 S450', tuple(
            replace(self.prototype(key), x=x, y=0, z=135, tilt=0)
            for key, x in zip(ORIGINAL_LIGHTS, (-125, 125))))

    def prototype(self, model_id):
        for part in self.sample.parts:
            if part.model_id == model_id:
                return part
        # Additional stock parts are independent of the example assembly.
        model = self.models[model_id]
        length, width, height = model.size
        return replace(make_part(model.kind, model.label), model_id=model_id,
                       length=length, width=width, height=height)


def check_models(diagram, models):
    for part in diagram.parts:
        if part.model_id is None:
            continue
        model = models.get(part.model_id)
        if model is None:
            raise DiagramError(f'部件「{part.name}」缺少模型，请到「系统设置 → 工位模型库」下载或更新后重试。')
        if model.kind != part.kind or model.size != (part.length, part.width, part.height):
            raise DiagramError(f'部件「{part.name}」的规格与模型库不一致。')


def _read_model(item):
    surfaces = []
    triangle_count = 0
    for surface in item['mesh']:
        color = surface['color']
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            raise ValueError('Bad surface color')
        points = np.asarray(surface['triangles'], dtype=np.float32)
        if (points.ndim != 2 or points.shape[1] != 9 or not len(points) or
                not np.isfinite(points).all()):
            raise ValueError('Bad CAD surface')
        triangle_count += len(points)
        points.setflags(write=False)
        surfaces.append((color, points.reshape(-1, 3, 3)))
    if not 0 < triangle_count <= MAX_MODEL_TRIANGLES:
        raise ValueError('Bad CAD triangle count')
    if item['kind'] not in PARTS or not isinstance(item['background'], bool):
        raise ValueError('Bad CAD model type')
    label, source = item['label'], item['source']
    if not all(isinstance(value, str) and value.isprintable() and value.strip() for value in (label, source)):
        raise ValueError('Bad CAD model label')
    ports = {key: _read_port(value) for key, value in item.get('ports', {}).items()}
    return CadModel(label, source, item['kind'], tuple(item['size']), item['background'], tuple(surfaces), ports)


def _read_port(item):
    point, axis = tuple(item['point']), tuple(item['axis'])
    motion = item.get('motion', 'plug')
    limits, clearance = tuple(item.get('limits', ())), item.get('clearance', 0)
    expected_limits = {'plug': 0, 'plane': 4, 'fixed': 0, 'slide': 2}[motion]
    if (len(point) != 3 or len(axis) != 3 or len(limits) != expected_limits or
            not all(math.isfinite(value) for value in (*point, *axis, *limits, clearance)) or
            abs(math.hypot(*axis)-1) > 1e-6 or clearance < 0 or
            any(low >= high for low, high in zip(limits[::2], limits[1::2]))):
        raise ValueError('Bad CAD mounting point')
    if motion == 'plane' and sum(value == 0 for value in axis) != 2:
        raise ValueError('Bad CAD plane normal')
    return Port(item['label'], item['interface'], point, axis, motion, limits, clearance)


def load_library(path):
    try:
        with gzip.open(path, 'rb') as stream:
            payload = stream.read(MAX_CATALOG_BYTES + 1)
        if len(payload) > MAX_CATALOG_BYTES:
            raise ValueError('CAD catalog too large')
        data = json.loads(payload)
        if data['schema'] != 'vt-station-models/1':
            raise ValueError('Bad CAD catalog schema')
        models = {}
        for item in data['models']:
            ident = item['id']
            if ident in models:
                raise ValueError('Duplicate model')
            models[ident] = _read_model(item)
        parts = {}
        for placement in data['placements']:
            model_id = placement['model']
            model = models[model_id]
            part = make_part(model.kind, placement['name'], placement['position'], tilt=placement['tilt'])
            length, width, height = model.size
            key = placement.get('key', part.id)
            if key in parts:
                raise ValueError('Duplicate CAD placement')
            parts[key] = replace(part, model_id=model_id, length=length, width=width, height=height)
        mates = [Mate(parts[row['child']].id, row['child_port'], parts[row['parent']].id, row['parent_port'])
                 for row in data.get('mates', ())]
        sample = validate_diagram(Diagram(data['title'], tuple(parts.values()), tuple(mates)))
        if not models or not sample.parts:
            raise ValueError('Missing CAD reference placements')
        check_mates(sample, models)
        return CadLibrary(models, sample)
    except (OSError, EOFError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as error:
        raise DiagramError('CV1 模型库无法读取，请重新解压完整安装包。') from error


def load_stock(path):
    """Read display meshes only. Native solids stay compressed until SW export."""
    try:
        with ZipFile(path) as archive:
            if archive.getinfo('models.json').file_size > 1_000_000:
                raise ValueError('Oversized index')
            index = json.loads(archive.read('models.json'))
            if index['schema'] != 'va-stock/1':
                raise ValueError('Bad stock version')
            result = {}
            for row in index['models']:
                ident = row['id']
                if not re.fullmatch(r'extra\.[a-z0-9.-]{1,56}', ident) or ident in result:
                    raise ValueError('Invalid stock key')
                if len(row['size']) != 3 or not all(0 < x <= 5000 for x in row['size']):
                    raise ValueError('Invalid stock dimensions')
                category = row['category']
                if not isinstance(category, str) or not category.strip():
                    raise ValueError('Invalid stock group')
                # Fixed little-endian float32, nine coordinates per facet.
                name = 'mesh/' + ident + '.bin'
                if archive.getinfo(name).file_size > MAX_MODEL_TRIANGLES * 36:
                    raise ValueError('Oversized mesh')
                vertices = np.frombuffer(archive.read(name), dtype='<f4').reshape(-1, 9)
                offset = 0
                for surface in row['mesh']:
                    count = surface['count']
                    if not isinstance(count, int) or count <= 0:
                        raise ValueError('Invalid mesh range')
                    surface['triangles'] = vertices[offset:offset+count]
                    offset += count
                if offset != len(vertices):
                    raise ValueError('Invalid triangle count')
                result[ident] = replace(_read_model(row), category=category,
                                        reference_mount=row.get('reference_mount') is True)
            return result
    except (BadZipFile, OSError, EOFError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as error:
        raise DiagramError('扩展零件库无法读取，请重新解压完整安装包。') from error


def bundled_library():
    return library_at(active_source().folder)


@lru_cache(maxsize=2)
def library_at(folder):
    catalog = folder / 'cv1.vtmodels.gz'
    stock = folder / 'catalog.zip'
    if not catalog.is_file() and not MOUNTED_LIGHTS.is_file():
        return None
    library = load_library(catalog) if catalog.is_file() else CadLibrary({}, Diagram('未命名工位'))
    if catalog.is_file() and stock.is_file():
        library = replace(library, models={**library.models, **load_stock(stock)})
        library.models.update(cv1_bars(library.models))
    if MOUNTED_LIGHTS.is_file():
        mounted = load_stock(MOUNTED_LIGHTS)
        if any(not key.startswith(MOUNT_PREFIX) or 'clamp' not in model.ports
               or model.kind not in ('bar', 'ring', 'backlight') for key, model in mounted.items()):
            raise DiagramError('带支架光源库缺少夹座或型号有误。')
        for key, model in mounted.items():
            if key in ORIGINAL_LIGHTS:
                mounted[key] = replace(model, category='特殊光源装配')
            elif model.category == '特殊光源装配':
                mounted[key] = replace(model, category='线光')
        library = replace(library, models={**library.models, **mounted})
        if not catalog.is_file() and all(key in mounted for key in ORIGINAL_LIGHTS):
            library = replace(library, sample=library.original_lights())
    return replace(library, models={key: _optical_model(key, model) for key, model in library.models.items()})
