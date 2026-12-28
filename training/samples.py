"""Read VisionMaster XML, grouping regions by source image before splitting."""
from pathlib import Path
import hashlib
import xml.etree.ElementTree as ET
import numpy as np
from PIL import Image, ImageDraw

def regions(folder):
    seen = set()
    for xml in sorted(folder.glob('*.xml')):
        node = ET.parse(xml).getroot()
        path = folder/Path(node.findtext('_ImagePath')).name
        if path.stem != xml.stem or path.stem.endswith('_t') or path.parent.resolve()!=folder.resolve():
            raise ValueError('标注与原图名称不一致：'+xml.name)
        with Image.open(path) as im:
            a = np.asarray(im.convert('L'))
        digest = hashlib.sha256(a.tobytes()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        boxes = []
        for obj in node.find('_ItemsData'):
            pts = [(round(float(p.findtext('x'))),round(float(p.findtext('y')))) for p in obj.find('_PolygonPoints')]
            if len(pts)<3 or not all(0<=x<a.shape[1] and 0<=y<a.shape[0] for x,y in pts):
                raise ValueError('多边形超出图片或不足三个点：'+xml.name)
            boxes.append((obj.findtext('flags'),pts))
        for i,(label,pts) in enumerate(boxes):
            x,y = zip(*pts)
            cx,cy=(min(x)+max(x))//2,(min(y)+max(y))//2
            half=round(1.26*max(max(x)-min(x),max(y)-min(y)))
            if label!='胶滴':
                print('Ignore', label, path.stem[-8:], (cx,cy), half)
                continue
            half=min(half,cx,cy,a.shape[0]-cy,a.shape[1]-cx,1024)
            if half<4: continue
            crop=a[cy-half:cy+half,cx-half:cx+half]
            def polygon(coords):
                m=Image.new('L',(2*half,2*half))
                ImageDraw.Draw(m).polygon([(u-cx+half,v-cy+half) for u,v in coords],fill=255)
                return np.asarray(m)
            mask=polygon(pts)
            others=np.zeros_like(mask)
            for j,(_,other) in enumerate(boxes):
                if j!=i:
                    others=np.maximum(others,polygon(other))
            if (mask & others).any():
                continue
            yield dict(id=path.stem[-8:]+'-'+str(i),file=path.name,group=digest,center=(cx,cy),
                       crop=crop,mask=mask,avoid=others)
