"""Shared client/server contract. Only pinned architectures and modules are accepted."""
from hashlib import sha256
from io import BytesIO
import json
import math
import re
import struct
from zipfile import ZipFile, BadZipFile

MODULE_VERSION = '1.1.0'
PACKAGE = f'va-defects-{MODULE_VERSION}.zip'
LIMIT = 1024 * 1024
LEGACY_FILES = {
    'infer.py': 'eff60f0e4930466e68175c2e40de6f747efd9fb9f96ea60a53d17b2d7f979d74',
    'model.py': 'bcfbfc11d35870fb1fe82c5603fc38560dc0f183d2422589b356344aebdcbcbe',
    'samples.py': 'c1d3a11fd3f7e3d752138c8d8ddd8555ac5490d333f6df980cbfd3b1f6a906aa',
    'train.py': 'f42b08cbfe5e5ff902d4730b8c647c603ba2522a569996de83da88fa75f76df7',
    'glue.safetensors': 'c4df995cfdfd5f6e174a6af45f1fde0cad920d40f814e5bdb27e943f84793c92',
}


FILES = {
    'infer.py': 'c0a9ec83a25e4889818fb1ad0debf8724fc8217c76fa3388f03db449314428c6',
    'model.py': 'f03988bf059bf3d6e642be8b01def4c309fd880d98a9743dd9e2406a93de0a89',
    'samples.py': 'c9984d375e2e28db1784de5017e2a775f658bd0477fa5bded5f4d3db73ca1fc0',
    'train.py': '1b8b4a68b2593f1f8dd876d3caee3e6ae952449ae831380f8d22766c2d74d6d5',
    'glue.safetensors': 'c4df995cfdfd5f6e174a6af45f1fde0cad920d40f814e5bdb27e943f84793c92',
    'joint.safetensors': 'd6ea042f72ef827dd671af04443103f614a9d8e7109083e806988cf755ce2acd',
}


def parse_package(data):
    try:
        if len(data) > LIMIT:
            raise ValueError('模块包过大。')
        with ZipFile(BytesIO(data)) as archive:
            expected = FILES if 'joint.safetensors' in archive.namelist() else LEGACY_FILES
            if sorted(archive.namelist()) != sorted(expected):
                raise ValueError('模块文件不完整或版本不匹配。')
            result = {}
            for name, digest in expected.items():
                if archive.getinfo(name).file_size > LIMIT:
                    raise ValueError('模块文件过大。')
                body = archive.read(name)
                if sha256(body).hexdigest() != digest:
                    raise ValueError(f'模块校验失败 · {name}')
                result[name] = body
            return result
    except (BadZipFile, RuntimeError, EOFError) as exc:
        raise ValueError('无法读取 AI 模块包。') from exc


def identity(name, version):
    if not isinstance(name, str) or not re.fullmatch(r'[\w\u4e00-\u9fff][\w\u4e00-\u9fff .-]{0,39}', name):
        raise ValueError('模型名称请使用 1～40 个中文、字母、数字、空格、点或短横线。')
    if not isinstance(version, str) or not re.fullmatch(r'(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}', version, re.ASCII):
        raise ValueError('模型版本应为三段数字，例如 1.0.0。')
    return name, version


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError('权重索引重复。')
    return dict(pairs)


# The spatial coordinate tensor distinguishes the two networks, even after a file rename.
SCHEMAS = {
    (384328, 'bab2f26590af9509997d9fccc04ca85b8ad918551b08facbf91f6e2a346bf5a6'): 'glue',
    (392520, 'fe0bdc57122ca3671097c8e70d2d587280c2ca7312ef48012271a2d0ab6f983f'): 'joint',
}


def model_kind(data):
    length = int.from_bytes(data[:8], 'little')
    if not 0 < length <= 16384 or len(data) > LIMIT:
        raise ValueError('模型文件大小或索引长度无效。')
    try:
        header = json.loads(data[8:8+length].decode('utf8'), object_pairs_hook=_unique)
        fingerprint = sha256(json.dumps(header, sort_keys=True).encode()).hexdigest()
    except (ValueError, RecursionError) as exc:
        raise ValueError('权重索引损坏。') from exc
    kind = SCHEMAS.get((len(data)-8-length, fingerprint))
    if not kind:
        raise ValueError('仅支持 VA 工具箱训练的胶滴和接头模型。')
    if not all(math.isfinite(x) for x, in struct.iter_unpack('<f', data[8+length:])):
        raise ValueError('权重含无效数值。')
    return kind


def validate_weights(data):
    model_kind(data)
    return sha256(data).hexdigest()
