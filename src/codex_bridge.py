"""Small, non-interactive Codex adapter for the VA script planner.

The caller supplies plain data and a JSON schema. Only the final structured
message crosses back into the application. No prompt is placed on argv.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import getproxies


class AssistantError(ValueError):
    pass


def codex_executable():
    # Resolve native binaries only. Avoid the shell and npm's .cmd wrapper,
    # especially when the desktop client is launched outside a terminal.
    if os.name != 'nt':
        return shutil.which('codex')
    paths = [Path(d) for d in os.get_exec_path() if d and Path(d).is_absolute()]
    for folder in paths:
        exe = folder / 'codex.exe'
        if exe.is_file():
            return str(exe)
    if os.environ.get('LOCALAPPDATA'):
        folder = Path(os.environ['LOCALAPPDATA'])/'OpenAI/Codex/bin'
        candidates = [p for p in folder.glob('*/codex.exe') if p.is_file()]
        if candidates:
            return str(max(candidates, key=lambda p: p.stat().st_mtime))
    for folder in paths:
        root = folder/'node_modules/@openai/codex'
        if root.is_dir():
            for exe in root.glob('**/vendor/*-pc-windows-msvc/codex/codex.exe'):
                return str(exe)
    return None


def check_cancel(cancel):
    if cancel and cancel.is_set():
        raise AssistantError('操作已停止，当前脚本没有改变。')


def _client_environment():
    env = os.environ.copy()
    for key in ('CODEX_THREAD_ID', 'CODEX_INTERNAL_ORIGINATOR_OVERRIDE', 'CODEX_SESSION_ID'):
        env.pop(key, None)
    # Desktop Codex can use the Windows proxy while an exec child misses it.
    # Honor explicit process settings and only inherit loopback HTTP proxies.
    if os.name == 'nt' and not any(k.upper() in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY') for k in env):
        for protocol, url in getproxies().items():
            if protocol not in ('http','https'):
                continue
            try:
                parsed = urlsplit(url)
                if (parsed.scheme in ('http','https') and parsed.port and not parsed.username and
                        parsed.hostname in ('localhost', '127.0.0.1', '::1')):
                    env[protocol.upper()+'_PROXY'] = url
            except ValueError:
                continue
    return env


def _diagnosis(stderr):
    # Never relay the CLI's raw diagnostics. They can include echoed input,
    # URLs, local paths and details of the user's authentication environment.
    text = stderr.decode('utf-8', 'replace').lower()
    if any(word in text for word in ('401', 'log in', 'sign in', 'login required', 'not authenticated')):
        return '本机 Codex 尚未登录或登录已过期，请登录后重试。'
    if any(word in text for word in ('usage limit', 'quota', 'rate limit', '429')):
        return 'Codex 的使用额度或速率已达上限，请稍后重试。'
    if 'unexpected argument' in text or 'unknown feature' in text:
        return '本机 Codex 版本不支持所需选项，请更新 Codex。'
    if any(word in text for word in ('connect', 'stream disconnected', 'network', 'timeout', 'dns')):
        return 'Codex 连接模型服务失败，请检查网络，或导入已有的修改单。'
    return 'Codex 未返回可用的修改单，请检查本机登录和模型服务。'


def request_plan(prompt, schema, cancel=None, timeout=120):
    executable = codex_executable()
    if not executable:
        raise AssistantError('未找到本机 Codex。可安装并登录 Codex，或直接导入修改单。')
    check_cancel(cancel)
    with tempfile.TemporaryDirectory(prefix='va_rules_') as work:
        root = Path(work)
        contract = root/'schema.json'
        result = root/'reply.json'
        contract.write_text(json.dumps(schema, ensure_ascii=False), encoding='utf-8')
        # Isolation from the current SOL/project and user-defined MCP servers.
        # Authentication remains with the local Codex client.
        args = [executable, 'exec', '--ignore-user-config', '--skip-git-repo-check',
                '--ephemeral', '--sandbox', 'read-only', '-c', 'web_search="disabled"',
                '-c', 'features.shell_tool=false', '-c', 'features.unified_exec=false',
                '-c', 'features.apps=false', '-c', 'features.multi_agent=false',
                '-c', 'features.memories=false', '-c', 'model_reasoning_effort="low"',
                '--output-schema', str(contract), '-o', str(result), '-']
        flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
        env = _client_environment()
        try:
            proc = subprocess.Popen(args, cwd=root, env=env, stdin=subprocess.PIPE,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **flags)
        except OSError as error:
            raise AssistantError('无法启动本机 Codex，请检查安装及运行权限。') from error
        with proc:
            end = time.monotonic() + timeout
            data = prompt.encode('utf-8')
            try:
                while True:
                    check_cancel(cancel)
                    if time.monotonic() >= end:
                        raise AssistantError('Codex 等待超时，未修改脚本。请稍后重试。')
                    try:
                        _, stderr = proc.communicate(data, timeout=.25)
                        break
                    except subprocess.TimeoutExpired:
                        data = None
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        check_cancel(cancel)
        if proc.returncode or not result.is_file():
            raise AssistantError(_diagnosis(stderr))
        if result.stat().st_size > 64_000:
            raise AssistantError('Codex 返回内容过大，请拆分修改要求。')
        try:
            return json.loads(result.read_text(encoding='utf-8-sig'))
        except (ValueError, OSError) as error:
            raise AssistantError('Codex 返回的修改单格式无效，请重新生成。') from error
