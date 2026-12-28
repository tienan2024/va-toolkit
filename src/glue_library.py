"""Opt-in GPU module and moderated model exchange on the VA server."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from glue_contract import FILES, LIMIT, MODULE_VERSION, PACKAGE, identity, parse_package, validate_weights
from update_service import LEGACY_MIRROR

# AI 模块与工位库走各自的入口，不能拼到软件 OTA 的 /stable 后面。
BASE = LEGACY_MIRROR + '/ai/v1'
LOCAL = Path(os.getenv('LOCALAPPDATA', Path.home()))/'VTStudioToolbox'/'glue'
MODULE = LOCAL/'modules'/MODULE_VERSION
WEIGHTS = MODULE/'glue.safetensors'
MODELS = LOCAL/'models'


def bounded_read(path):
    with Path(path).open('rb') as stream:
        data = stream.read(LIMIT+1)
    if len(data) > LIMIT:
        raise ValueError('文件过大，请选择卫品胶滴模块或权重。')
    return data


def ready():
    try:
        return (not MODULE.is_symlink() and {p.name for p in MODULE.iterdir()} == FILES.keys()
                and all(not (MODULE/name).is_symlink() and sha256(bounded_read(MODULE/name)).hexdigest() == digest
                        for name, digest in FILES.items()))
    except (OSError, ValueError):
        return False


def install(data):
    files = parse_package(data)
    MODULE.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MODULE.parent) as tmp:
        stage = Path(tmp)/'package'
        stage.mkdir()
        for name, body in files.items():
            (stage/name).write_bytes(body)
        if ready():
            return
        backup = MODULE.with_name('damaged-'+uuid4().hex)
        if MODULE.exists():
            MODULE.rename(backup)
        try:
            stage.rename(MODULE)
        except OSError:
            if backup.exists() and not MODULE.exists():
                backup.rename(MODULE)
            raise


def uninstall():
    # The module folder is isolated from user-trained weights and runs.
    if not ready():
        raise ValueError('模块已缺失或损坏，请先修复。')
    with TemporaryDirectory(dir=MODULE.parent) as tmp:
        MODULE.rename(Path(tmp)/'removed')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('杭州服务返回重定向，已停止传输。')


def request(route, token, body=None):
    token = token.strip()
    if not re.fullmatch(r'[a-zA-Z0-9_.-]{16,256}', token):
        raise ValueError('请填写管理员分配的 AI 访问码。')
    headers = {'Authorization': 'Bearer '+token, 'Content-Type': 'application/octet-stream'}
    req = Request(BASE+'/'+route, data=body, headers=headers)
    try:
        with build_opener(NoRedirect()).open(req, timeout=15) as response:
            data = response.read(LIMIT+1)
            if len(data) > LIMIT:
                raise ValueError('服务器响应过大。')
            return data
    except HTTPError as exc:
        messages = {401:'访问码无效。', 403:'当前访问码没有上传权限。', 404:'杭州服务未上线或资源不存在。',
                    409:'该名称和版本已提交，请提高版本号。', 413:'文件过大。', 422:'服务器拒绝了模型格式。'}
        raise ValueError(messages.get(exc.code, f'杭州服务返回 HTTP {exc.code}。')) from exc
    except (URLError, TimeoutError) as exc:
        raise ValueError('无法连接杭州模型服务，请检查网络或使用离线安装包。') from exc


def fetch_module(token):
    install(request('modules/'+PACKAGE, token))


def catalog(token):
    rows = json.loads(request('models', token))
    if not isinstance(rows, list):
        raise ValueError('模型列表无效。')
    for row in rows:
        identity(row['name'], row['version'])
        if not re.fullmatch('[0-9a-f]{64}', row['sha256']):
            raise ValueError('模型摘要无效。')
    return rows


def upload(data, name, version, token):
    from urllib.parse import urlencode
    identity(name, version)
    digest = validate_weights(data)
    query = urlencode(dict(name=name, version=version))
    result = json.loads(request('submissions?'+query, token, data))
    if result.get('status') != 'pending' or result.get('sha256') != digest:
        raise ValueError('未收到有效的待审核回执，请向管理员核对。')
    return int(result['id'])


def download(row, token):
    name, version = identity(row['name'], row['version'])
    digest = row['sha256']
    if not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('模型摘要无效。')
    data = request('models/'+digest, token)
    if validate_weights(data) != digest:
        raise ValueError('模型摘要与审核版本不符。')
    MODELS.mkdir(parents=True, exist_ok=True)
    path = MODELS / f'VA-{name}-{version}-{digest[:12]}.safetensors'
    with TemporaryDirectory(dir=MODELS) as tmp:
        stage = Path(tmp)/'verified'
        stage.write_bytes(data)
        stage.replace(path)
    return path
