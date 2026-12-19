"""Pack verified, standalone SolidWorks parts and their local tessellations."""
import argparse
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from station_cad import load_stock


def reduce_mesh(mesh, limit=14000):
    """Cluster vertices for thumbnails only. Never alter the production solid."""
    if len(mesh) <= limit:
        return mesh
    for cell in (.2, .35, .5, .8, 1., 1.5, 2., 3., 4., 6.):
        points = mesh.reshape(-1, 3)
        # Compact positive integer IDs avoid a costly sort of 3D tuples.
        indices = np.rint((points - points.min(0)) / cell).astype('int64')
        ids = np.ravel_multi_index(indices.T, indices.max(0) + 1)
        _, first, reverse = np.unique(ids, return_index=True, return_inverse=True)
        tri = reverse.reshape(-1, 3)
        tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])]
        if 0 < len(tri) <= limit:
            return points[first[tri]]
    raise ValueError('Could not simplify stock part')


def pack(manifest, output):
    """The local manifest defines measured pivots, axes, and compatible ports."""
    native = {'models': {}, 'references': {}}
    display = []
    tmp = output.with_suffix('.zip.tmp')
    try:
        with ZipFile(tmp, 'w', compression=ZIP_DEFLATED, compresslevel=4) as archive:
            for row in json.loads(manifest.read_bytes()):
                ident = row['id']
                source = manifest.parent / row.pop('part')
                if source.suffix.lower() != '.sldprt':
                    raise ValueError('Only verified self-contained parts can be packed')
                rotation = np.array(row.pop('rotation')).reshape(3, 3)
                origin = np.array(row.pop('origin'))
                if not np.allclose(rotation @ rotation.T, np.eye(3)) or np.linalg.det(rotation) < .999:
                    raise ValueError('Invalid coordinate system')
                raw = np.load(source.with_suffix('.npy'), allow_pickle=False)
                mesh = (raw @ rotation + origin) * 1000
                row['size'] = np.ptp(mesh, axis=(0, 1)).round(3).tolist()
                mesh = reduce_mesh(mesh)
                color = row.pop('color')
                # One optional offset plane lets a combined assembly retain a
                # separate colour for the light in the canvas and palette.
                split = row.pop('accent_below', None)
                if split is not None:
                    low = mesh[:, :, 2].mean(1) < split
                    groups = [(color, mesh[~low]), ('#cb8127', mesh[low])]
                else:
                    groups = [(color, mesh)]
                row['mesh'] = [{'color': c, 'count': len(m)} for c, m in groups]
                archive.writestr('mesh/' + ident + '.bin',
                                 b''.join(m.astype('<f4').tobytes() for _, m in groups))
                name = 'stock/' + ident + '.SLDPRT'
                archive.write(source, name)
                native['models'][ident] = dict(file=name, configuration=row.pop('configuration'),
                                                rotation=rotation.flatten().tolist(), origin=origin.tolist())
                native['references'][name] = []
                display.append(row)
            archive.writestr('parts.json', json.dumps(native))
            archive.writestr('models.json', json.dumps(dict(schema='va-stock/1', models=display)))
        if not display or len(load_stock(tmp)) != len(display):
            raise ValueError('Catalog verification failed')
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    pack(args.manifest, args.output)
