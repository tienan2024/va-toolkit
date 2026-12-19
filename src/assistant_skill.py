"""Install this version's operator skill without changing Codex configuration."""
import hashlib
import json
import os
from pathlib import Path
from resource_paths import RESOURCE_ROOT
import sys
import tempfile

FILES = ('SKILL.md', 'agents/openai.yaml', 'references/operations.md')
SOURCE = RESOURCE_ROOT / 'skills/va-toolkit'


def _command():
    if getattr(sys, 'frozen', False):
        cli = Path(sys.executable).with_name('VAToolkitCLI.exe')
        if not cli.is_file():
            raise ValueError('未找到同版本 VAToolkitCLI.exe，请保留完整便携目录。')
        return {'executable':str(cli), 'arguments':[]}
    return {'executable':sys.executable,
            'arguments':['-X', 'utf8', str(Path(__file__).resolve().with_name('cli.py'))]}


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        temp = Path(f.name)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def install_skill():
    root = Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').expanduser()
    if not root.is_absolute():
        raise ValueError('CODEX_HOME 需要使用绝对路径。')
    directory = root/'skills/va-toolkit'
    stamp = directory/'.va-toolkit-files.json'
    content = {name:(SOURCE/name).read_bytes() for name in FILES}
    content['entry.json'] = json.dumps(_command(), ensure_ascii=False, indent=2).encode('utf-8')
    if directory.is_symlink() or directory.resolve() != (directory.parent.resolve()/directory.name):
        raise ValueError('同名技能目录是链接，请先核对位置。')
    if directory.exists() and any(directory.iterdir()):
        if not stamp.is_file():
            raise ValueError('已有其他同名技能，已保留原目录。')
        tracked = json.loads(stamp.read_bytes())
        for name in content:
            path = directory/name
            if not path.resolve().is_relative_to(directory.resolve()):
                raise ValueError('已有技能文件指向外部，已停止安装。')
            if path.exists() and (not path.is_file() or _digest(path.read_bytes()) != tracked.get(name)):
                raise ValueError(f'已保留本机手动修改的 {name}，未覆盖技能。')
    for name, data in content.items():
        _save(directory/name, data)
    _save(stamp, json.dumps({name:_digest(data) for name, data in content.items()}).encode('utf-8'))
    return directory
