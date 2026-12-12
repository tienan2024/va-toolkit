"""Load the local SolidWorks-derived display library for the station editor."""
from dataclasses import dataclass, replace
from functools import lru_cache
import gzip
import json
import math
from pathlib import Path
import re

import numpy as np

from station_diagram import Diagram, DiagramError, Mate, PARTS, make_part, validate_diagram
from station_mates import Port, check_mates

CATALOG_PATH = Path(__file__).resolve().parent / 'assets' / 'station-cad' / 'cv1.vtmodels.gz'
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


@dataclass(frozen=True)
class CadLibrary:
    models: dict[str, CadModel]
    sample: Diagram

    def prototype(self, model_id):
        return next(part for part in self.sample.parts if part.model_id == model_id)


def check_models(diagram, models):
    for part in diagram.parts:
        if part.model_id is None:
            continue
        model = models.get(part.model_id)
        if model is None:
            raise DiagramError(f'部件「{part.name}」缺少模型库，请使用含该模型的版本打开。')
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


@lru_cache(maxsize=1)
def bundled_library():
    return load_library(CATALOG_PATH) if CATALOG_PATH.is_file() else None
