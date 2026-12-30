"""Exercises the dual-model contract without requiring a CUDA machine or real production images."""
import base64
import json
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image
from engine import Settings, SynthesisError, generate_batch
from glue_ai import GlueJob
from glue_contract import PACKAGE, model_kind
import glue_library as library
from training.samples import split
from joint_render import SHAPES, resolve_style, transmission


def write_example(folder, name, level, points, label='面层接头'):
    Image.new('L',(256,128),level).save(folder/(name+'.bmp'))
    polygon = ''.join(f'<P><x>{x}</x><y>{y}</y></P>' for x,y in points)
    (folder/(name+'.xml')).write_text(
        f'<R><_ImagePath>{name}.bmp</_ImagePath><_ItemsData><Item><flags>{label}</flags>'
        f'<_PolygonPoints>{polygon}</_PolygonPoints></Item></_ItemsData></R>', encoding='utf8')


def test_grouped_joint_split_and_bad_files(tmp_path):
    rect = [(0,43),(256,40),(256,57),(0,60)]
    write_example(tmp_path,'a',180,rect)
    write_example(tmp_path,'b',180,rect)
    write_example(tmp_path,'c',160,[(60,0),(75,0),(75,128),(60,128)],'接头')
    write_example(tmp_path,'d',140,[(0,0),(100,0),(100,10),(0,10)])
    write_example(tmp_path,'e',140,rect,'接头大污点')
    (tmp_path/'broken.xml').write_text('')
    rows,c = split([tmp_path],'joint')
    assert c['重复原图']==c['损坏文件或标注']==c['两侧背景不足']==c['其他类别']==1
    assert len(rows)==2 and c['train']==c['val']==1
    assert all(r['crop'].shape[1]>r['crop'].shape[0] for r in rows)
    assert rows[0]['group'] != rows[1]['group']


@pytest.mark.parametrize('vertical',[True,False])
def test_joint_preserves_rgb_and_label(tmp_path,vertical):
    job=GlueJob('unused','joint.safetensors',24,1.2,kind='joint',length=140,vertical=vertical,style='raw')
    job.device,job.digest='mock','test'
    def response(payload):
        seed,dims=json.loads(payload)
        assert dims==[24,140]
        density=np.linspace(-.6,.7,num=24*140,dtype='<f4')
        return dict(field=base64.b64encode(density).decode(),peak_mib=1.)
    job.ask=response
    source=tmp_path/'ok.bmp'
    frame=Image.new('RGB',(360,380),(225,120,100))
    frame.save(source)
    s=Settings(class_name='面层接头',rois=((0,0,.05,.05),(.5,.5,1,1)),samples_per_ok=1)
    result=generate_batch([str(source)],None,s,str(tmp_path),generator=job)
    folder=Path(result['run_dir'])
    row=json.loads((folder/'manifest.jsonl').read_text(encoding='utf8'))
    assert row['mode']=='ai-joint-v1' and row['selected_roi_index']==1
    x,y,r,b=row['placement_xyxy']
    assert (r-x,b-y)==((24,140) if vertical else (140,24))
    assert ET.parse(folder/row['vt_xml']).findtext('.//flags')=='面层接头'
    with Image.open(folder/row['image']) as im, Image.open(folder/row['mask']) as mask:
        assert im.getpixel((x,y))[0]==255  # no brightening overflow
        assert np.array_equal((np.asarray(im)!=np.asarray(frame)).any(2),np.asarray(mask)>0)
    job.length=30
    with pytest.raises(SynthesisError,match='2 倍'):
        job.dimensions()


def test_legacy_and_dual_module_ui(tmp_path,monkeypatch):
    root=Path(__file__).resolve().parents[1]/'release'/'ai'
    legacy=root/'va-glue-1.0.0.zip'
    if not legacy.exists() or not (root/PACKAGE).exists():
        pytest.skip('Private GPU modules unavailable')
    monkeypatch.setattr(library,'MODULE',tmp_path/'modules'/library.MODULE_VERSION)
    monkeypatch.setattr(library,'MODELS',tmp_path/'models')
    monkeypatch.setenv('QT_QPA_PLATFORM','offscreen')
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    import glue_ui
    from app import MainWindow
    monkeypatch.setattr(glue_ui,'paths',lambda: QSettings(str(tmp_path/'settings.ini'),QSettings.Format.IniFormat))
    app=QApplication.instance() or QApplication([])
    library.install(legacy.read_bytes())
    w=MainWindow(embedded=True)
    ai=w.ai
    w.source_mode.setCurrentIndex(1)
    assert not ai.kind.model().item(1).isEnabled()
    assert model_kind(ai.plan()[0].weights.read_bytes())=='glue'
    library.install((root/PACKAGE).read_bytes())
    ai.refresh_module()
    ai.kind.setCurrentIndex(1)
    ai.output_label.setCurrentIndex(1)
    ai.direction.setCurrentIndex(1)
    job,s=ai.plan()
    assert job.vertical and s.class_name=='面层接头'
    assert job.style == 'mixed' and job.darkness == 64 and not job.span
    assert ai.gain.isHidden() and not ai.darkness.isHidden()
    ai.span.setChecked(True)
    assert not ai.length.isEnabled() and ai.plan()[0].span
    ai.style_choice.setCurrentIndex(ai.style_choice.findData('raw'))
    assert ai.darkness.isHidden() and not ai.gain.isHidden()
    assert ai.span.isHidden() and ai.length.isEnabled() and not ai.plan()[0].span
    ai.style_choice.setCurrentIndex(0)
    assert model_kind(job.weights.read_bytes())=='joint'
    dlg=glue_ui.Training(ai)
    assert dlg.kind=='joint'
    dlg.python.setText(sys.executable)
    dlg.source.setText(str(tmp_path))
    for name,level in [('a',150),('b',180)]:
        write_example(tmp_path,name,level,[(0,45),(256,45),(256,60),(0,60)])
    dlg.inspect_data()
    assert dlg.proc.waitForFinished(15000)
    app.processEvents()
    assert '训练 1 处' in dlg.dataset.text() and '验证 1 处' in dlg.dataset.text()
    dlg.close()
    ai.kind.setCurrentIndex(0)
    assert ai.plan()[1].class_name=='胶滴'
    library.uninstall()
    assert library.active_module().name=='1.0.0'
    w.deleteLater()
    app.processEvents()


def test_joint_style_schedule_and_darkness():
    depth = np.zeros((48,512), np.float32)
    for start in [0,1234,2147483647]:
        styles = [resolve_style('mixed', start+i, start) for i in range(20)]
        assert all(set(styles[i:i+5]) == set(SHAPES) for i in range(0,20,5))
        assert all(a != b for a,b in zip(styles,styles[1:]))
    masks = set()
    for style in SHAPES:
        t = transmission(depth, 1234, style, 64)
        assert np.array_equal(t, transmission(depth, 1234, style, 64))
        assert np.all((0 <= t) & (t <= 1))
        assert np.median(t[t < .997]) < .55
        assert np.all(transmission(depth, 1234, style, 80) <= t)
        assert not np.array_equal(t, transmission(depth, 1235, style, 64))
        masks.add((t < .997).tobytes())
    assert len(masks) == len(SHAPES)


@pytest.mark.parametrize('vertical',[True,False])
def test_joint_span_and_mixed_batch(tmp_path,vertical):
    job = GlueJob('unused','joint.safetensors',24,1.,kind='joint',vertical=vertical,span=True)
    job.device,job.digest='mock','test'
    def response(payload):
        _, dims = json.loads(payload)
        assert dims==[24,180 if vertical else 160]
        return dict(field=base64.b64encode(np.zeros(dims, dtype='<f4')).decode(),peak_mib=1.)
    job.ask=response
    source=tmp_path/'ok.bmp'
    frame=Image.new('RGB',(320,360),(190,133,200))
    frame.save(source)
    s=Settings(class_name='接头',rois=((0,0,.05,.05),(.5,.5,1,1)),samples_per_ok=5,seed=1234)
    folder=Path(generate_batch([str(source)],None,s,str(tmp_path),generator=job)['run_dir'])
    cfg = json.loads((folder/'ai-settings.json').read_text(encoding='utf8'))
    assert cfg['span_roi'] and cfg['length_px'] is None and cfg['joint_style']=='mixed'
    rows=[json.loads(x) for x in (folder/'manifest.jsonl').read_text(encoding='utf8').splitlines()]
    assert {r['resolved_style'] for r in rows}==set(SHAPES)
    for r in rows:
        x,y,right,bottom=r['bbox_xyxy']
        assert x>=160 and y>=180 and r['darkness_pct']==64
        assert (y,bottom)==(180,360) if vertical else (x,right)==(160,320)
        assert r['length_px']==(180 if vertical else 160)
        assert Path(r['vt_xml']).stem == Path(r['image']).stem
        assert ET.parse(folder/r['vt_xml']).findtext('.//flags')=='接头'
        with Image.open(folder/r['image']) as dst, Image.open(folder/r['mask']) as mask:
            assert np.array_equal(np.any(np.asarray(dst)!=np.asarray(frame),axis=2), np.asarray(mask)>0)
    with pytest.raises(SynthesisError,match='范围'):
        job.allowed(Image.new('L',(40,40)),s)
