"""Private VA model API. Mount behind HTTPS at /updates/va-toolkit/ai/v1."""
import argparse
from contextlib import closing
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from glue_contract import LIMIT, PACKAGE, identity, parse_package, validate_weights

ROOT = Path(os.environ.get('VA_AI_ROOT', '/var/lib/va-ai'))


def database():
    db = sqlite3.connect(ROOT/'models.sqlite')
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS submissions (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, version TEXT NOT NULL,
        sha256 TEXT NOT NULL, body BLOB NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
        submitted TEXT DEFAULT CURRENT_TIMESTAMP, reviewed TEXT, reviewer TEXT,
        UNIQUE(name,version))""")
    return db


def access(env):
    value = env.get('HTTP_AUTHORIZATION', '')
    if not re.fullmatch(r'Bearer [a-zA-Z0-9_.-]{16,256}', value):
        return None
    for role in ('UPLOAD','READ'):
        expected = os.environ.get('VA_AI_'+role+'_TOKEN', '')
        if expected and hmac.compare_digest(value[7:], expected):
            return role
    return None


def handle(env):
    role = access(env)
    if not role:
        return '401 Unauthorized', {}
    method, path = env['REQUEST_METHOD'], env['PATH_INFO']
    if method == 'GET' and path == '/modules/'+PACKAGE:
        data = (ROOT/PACKAGE).read_bytes()
        parse_package(data)
        return '200 OK', data
    with closing(database()) as db:
        if method == 'GET' and path == '/models':
            rows = db.execute("SELECT name,version,sha256 FROM submissions WHERE status='approved' ORDER BY id DESC LIMIT 500")
            return '200 OK', [dict(row) for row in rows]
        if method == 'GET' and re.fullmatch('/models/[0-9a-f]{64}',path):
            row = db.execute("SELECT body FROM submissions WHERE sha256=? AND status='approved'",(path[8:],)).fetchone()
            if row:
                return '200 OK', row[0]
        if method == 'POST' and path == '/submissions':
            if role != 'UPLOAD':
                return '403 Forbidden', {}
            args = parse_qs(env.get('QUERY_STRING',''), max_num_fields=2, strict_parsing=True)
            name,version = identity(args['name'][0],args['version'][0])
            size = int(env.get('CONTENT_LENGTH') or '0')
            if not 0 < size <= LIMIT:
                return '413 Payload Too Large', {}
            data = env['wsgi.input'].read(size)
            if len(data) != size:
                return '400 Bad Request', {}
            digest = validate_weights(data)
            with db:
                cursor = db.execute('INSERT INTO submissions(name,version,sha256,body) VALUES(?,?,?,?)',
                                    (name,version,digest,data))
            return '201 Created', dict(id=cursor.lastrowid,status='pending',sha256=digest)
    return '404 Not Found', {}


def application(env, start_response):
    try:
        status, payload = handle(env)
    except sqlite3.IntegrityError:
        status, payload = '409 Conflict', {}
    except (ValueError,KeyError,IndexError):
        status, payload = '422 Unprocessable Entity', {}
    except FileNotFoundError:
        status, payload = '404 Not Found', {}
    binary = isinstance(payload,bytes)
    body = payload if binary else json.dumps(payload,ensure_ascii=False).encode()
    start_response(status,[('Content-Type','application/octet-stream' if binary else 'application/json'),
                           ('Content-Length',str(len(body))),('Cache-Control','no-store')])
    return [body]


def review(db, number, decision, reviewer):
    if decision not in ('approved','rejected') or not reviewer.strip():
        raise ValueError('需要审核结果与审核人。')
    with db:
        row = db.execute("SELECT body,sha256 FROM submissions WHERE id=? AND status='pending'",(number,)).fetchone()
        if not row or (decision == 'approved' and validate_weights(row[0]) != row[1]):
            raise ValueError('记录不在待审状态或文件已损坏。')
        changed = db.execute("""UPDATE submissions SET status=?,reviewer=?,reviewed=CURRENT_TIMESTAMP
                                WHERE id=? AND status='pending'""",(decision,reviewer,number))
        if changed.rowcount != 1:
            raise ValueError('记录已被其他管理员处理。')


def main():
    parser = argparse.ArgumentParser(description='审核命令仅供服务器管理员执行')
    actions = parser.add_subparsers(dest='action',required=True)
    actions.add_parser('list')
    export = actions.add_parser('export')
    export.add_argument('id',type=int)
    export.add_argument('output',type=Path)
    for action in ('approve','reject'):
        sub = actions.add_parser(action)
        sub.add_argument('id',type=int)
        sub.add_argument('--reviewer',required=True)
    args = parser.parse_args()
    with closing(database()) as db:
        if args.action == 'list':
            for row in db.execute('SELECT id,name,version,sha256,status,submitted,reviewed,reviewer FROM submissions ORDER BY id DESC'):
                print(json.dumps(dict(row),ensure_ascii=False))
        elif args.action == 'export':
            row = db.execute('SELECT body,sha256 FROM submissions WHERE id=?',(args.id,)).fetchone()
            if not row or validate_weights(row[0]) != row[1]:
                raise ValueError('模型不存在或摘要异常。')
            with args.output.open('xb') as stream:
                stream.write(row[0])
        else:
            review(db,args.id,'approved' if args.action=='approve' else 'rejected',args.reviewer)


if __name__=='__main__':
    main()
