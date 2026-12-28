"""Shared client/server contract. Only this model architecture and module are accepted."""
from hashlib import sha256
from io import BytesIO
import json
import math
import re
import struct
from zipfile import ZipFile, BadZipFile

MODULE_VERSION = '1.0.0'
PACKAGE = f'va-glue-{MODULE_VERSION}.zip'
LIMIT = 512 * 1024
FILES = {
    'infer.py': 'eff60f0e4930466e68175c2e40de6f747efd9fb9f96ea60a53d17b2d7f979d74',
    'model.py': 'bcfbfc11d35870fb1fe82c5603fc38560dc0f183d2422589b356344aebdcbcbe',
    'samples.py': 'c1d3a11fd3f7e3d752138c8d8ddd8555ac5490d333f6df980cbfd3b1f6a906aa',
    'train.py': 'f42b08cbfe5e5ff902d4730b8c647c603ba2522a569996de83da88fa75f76df7',
    'glue.safetensors': 'c4df995cfdfd5f6e174a6af45f1fde0cad920d40f814e5bdb27e943f84793c92',
}


def parse_package(data):
    try:
        if len(data) > LIMIT:
            raise ValueError('模块包过大。')
        with ZipFile(BytesIO(data)) as archive:
            if sorted(archive.namelist()) != sorted(FILES):
                raise ValueError('模块文件不完整或版本不匹配。')
            result = {}
            for name, digest in FILES.items():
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


def validate_weights(data):
    """Require exactly the 43 expected tensors, their dtypes, shapes and byte ranges."""
    length = int.from_bytes(data[:8], 'little')
    if not 0 < length <= 16384 or len(data) != 8 + length + 384328:
        raise ValueError('权重大小与卫品胶滴模型不匹配。')
    try:
        header = json.loads(data[8:8+length].decode('utf8'), object_pairs_hook=_unique)
        fingerprint = sha256(json.dumps(header, sort_keys=True).encode()).hexdigest()
    except (ValueError, RecursionError) as exc:
        raise ValueError('权重索引损坏。') from exc
    if fingerprint != 'bab2f26590af9509997d9fccc04ca85b8ad918551b08facbf91f6e2a346bf5a6':
        raise ValueError('仅支持工具箱生成的卫品胶滴权重，不能附带额外元数据。')
    if not all(math.isfinite(x) for x, in struct.iter_unpack('<f', data[8+length:])):
        raise ValueError('权重含无效数值。')
    return sha256(data).hexdigest()
