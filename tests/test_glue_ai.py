"""Run under the standard desktop environment without a GPU; package smoke tests exercise CUDA."""
import base64
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
import pytest
from engine import Settings,SynthesisError,generate_batch
from glue_ai import GlueJob,WEIGHTS,worker_args

def fixture_job():
    job=GlueJob('unused',WEIGHTS,40,1.)
    job.device='test'
    job.digest='test'
    def response(payload):
        seed,w=json.loads(payload)
        z=np.zeros((w,w),dtype='<f4')
        z[4:20,10:30]=.15+seed%10*.01
        return dict(field=base64.b64encode(z.tobytes()).decode(),peak_mib=1.)
    job.ask=response
    return job

@pytest.mark.parametrize('mode',['L','RGB'])
def test_ai_export(tmp_path,mode):
    job=fixture_job()
    frame=Image.new(mode,(210,156),170 if mode=='L' else (65,170,225))
    path=tmp_path/'frame.bmp'
    frame.save(path)
    s=Settings(class_name='胶滴',seed=1234,samples_per_ok=2,rois=((0,0,.1,.1),(.5,.5,1,1)))
    a,m,r=job.make(frame,s,s.seed)
    assert r['selected_roi_index']==1
    assert m.getbbox()[0]>=105 and m.getbbox()[1]>=78
    assert r['bbox_xyxy']==list(m.getbbox())
    summary=generate_batch([str(path)],None,s,str(tmp_path),generator=job)
    run=Path(summary['run_dir'])
    items=[json.loads(l) for l in (run/'manifest.jsonl').read_text(encoding='utf8').splitlines()]
    assert len(items)==2 and items[0]['seed']==1234
    assert items[0]['mode']=='ai-glue-v1'
    assert (run/'ai-settings.json').exists() and not (run/'recipe.json').exists()
    with Image.open(run/items[0]['image']) as im:
        assert im.tobytes()==a.tobytes()
        delta=np.asarray(frame)!=np.asarray(im)
        assert np.array_equal(np.asarray(m)>0,delta if mode=='L' else delta.any(2))
    assert ET.parse(run/items[0]['vt_xml']).findtext('.//flags')=='胶滴'
    with Image.open(path) as original:
        assert original.tobytes()==frame.tobytes()

def test_ai_limits_and_missing_gpu(tmp_path):
    job=fixture_job()
    with pytest.raises(SynthesisError,match='放不进'):
        job.allowed(Image.new('L',(24,24)),Settings())
    with pytest.raises(SynthesisError,match='CUDA'):
        worker_args(tmp_path/'not-found.exe','infer.py')
    with pytest.raises(SynthesisError,match='没有可见变化'):
        job.make(Image.new('L',(100,100),0),Settings(),5)


def test_source_mode_preserves_ng_and_separate_ai_regions(monkeypatch):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    from app import MainWindow
    app = QApplication.instance() or QApplication([])
    window = MainWindow(embedded=True)
    try:
        window.method.setCurrentIndex(window.method.findData('transmission'))
        window._set_roi_from_points([(10, 10), (80, 90)], (100, 100), 'NG')
        original = window.settings()
        window.source_mode.setCurrentIndex(1)
        assert window.ai.active and window.roi_regions() == []
        window._set_roi_from_points([(0, 0), (50, 50)], (100, 100), 'OK')
        assert window.settings() == original
        window.source_mode.setCurrentIndex(0)
        assert not window.ai.active and window.settings() == original
        assert window.roi_regions() == [(0.1, 0.1, 0.8, 0.9)]
        window.source_mode.setCurrentIndex(1)
        assert window.roi_regions() == [(0., 0., 0.5, 0.5)]
    finally:
        window.deleteLater()
        app.processEvents()
