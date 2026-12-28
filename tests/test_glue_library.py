from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Thread
from wsgiref.simple_server import make_server
from zipfile import ZipFile

import pytest
import glue_library as library
from glue_contract import FILES, PACKAGE, validate_weights
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import ai_service


@pytest.fixture
def module(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    weights = root/'assets/glue.safetensors'
    # The optional module can be tested without copying weights into the source tree.
    offline = root / 'release' / 'ai' / PACKAGE
    if weights.exists():
        initial = weights.read_bytes()
    elif offline.exists():
        initial = library.parse_package(offline.read_bytes())[weights.name]
    else:
        pytest.skip('private initial weights not installed')
    with ZipFile(tmp_path/PACKAGE,'w') as z:
        for name in FILES:
            z.writestr(name,initial if name==weights.name else
                       (root/'training'/name).read_bytes().replace(b'\r\n',b'\n'))
    monkeypatch.setattr(library,'MODULE',tmp_path/'modules/1.0.0')
    monkeypatch.setattr(library,'MODELS',tmp_path/'user')
    return (tmp_path/PACKAGE).read_bytes()


def test_install_repair_uninstall(tmp_path,module):
    assert not library.ready()
    library.install(module)
    assert library.ready()
    with pytest.raises(ValueError):
        library.install(module[:200])
    assert library.ready()
    (library.MODULE/'train.py').write_text('changed')
    assert not library.ready()
    library.install(module)
    assert library.ready()
    (tmp_path/'user').mkdir()
    keep=tmp_path/'user/keep'
    keep.touch()
    library.uninstall()
    assert not library.ready() and keep.exists()


def test_upload_review_download(tmp_path,monkeypatch,module):
    monkeypatch.setattr(ai_service,'ROOT',tmp_path)
    reader,writer='test-reader-000001','test-writer-000001'
    monkeypatch.setenv('VA_AI_READ_TOKEN',reader)
    monkeypatch.setenv('VA_AI_UPLOAD_TOKEN',writer)
    with make_server('127.0.0.1',0,ai_service.application) as server:
        monkeypatch.setattr(library,'BASE',f'http://127.0.0.1:{server.server_port}')
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            library.fetch_module(reader)
            data=(library.MODULE/'glue.safetensors').read_bytes()
            with pytest.raises(ValueError):
                library.upload(data,'胶滴','1.0.0',reader)
            n=library.upload(data,'胶滴','1.0.0',writer)
            assert library.catalog(reader)==[]
            with pytest.raises(ValueError):
                library.request('models/'+sha256(data).hexdigest(),reader)
            with pytest.raises(ValueError):
                library.upload(data,'胶滴','1.0.0',writer)
            with closing(ai_service.database()) as db:
                ai_service.review(db,n,'approved','test')
                with pytest.raises(ValueError):
                    ai_service.review(db,n,'rejected','test')
                m=library.upload(data,'胶滴','1.0.1',writer)
                ai_service.review(db,m,'rejected','test')
            rows=library.catalog(reader)
            assert len(rows)==1 and rows[0]['version']=='1.0.0'
            assert library.download(rows[0],reader).read_bytes()==data
        finally:
            server.shutdown()
            thread.join()


def test_reject_non_model():
    for data in (b'PK',b'not weights',b'\0'*384336):
        with pytest.raises(ValueError):
            validate_weights(data)
