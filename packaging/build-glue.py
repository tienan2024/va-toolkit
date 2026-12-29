"""Create the separately distributed GPU module. No training samples or user preferences."""
from pathlib import Path
import argparse
import hashlib
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from glue_contract import PACKAGE, parse_package
FILES = ['infer.py', 'model.py', 'samples.py', 'train.py']


def build(destination, weights):
    payload = {name: (ROOT/'training'/name).read_bytes().replace(b'\r\n', b'\n') for name in FILES}
    for name in ('glue.safetensors','joint.safetensors'):
        payload[name] = (weights/name).read_bytes()
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / PACKAGE
    with ZipFile(path, 'x', ZIP_DEFLATED) as archive:
        for name, data in payload.items():
            archive.writestr(name, data)
            print(f"    '{name}': '{hashlib.sha256(data).hexdigest()}',")
    parse_package(path.read_bytes())
    print(path, path.stat().st_size)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--weights', type=Path, default=ROOT/'assets')
    args = parser.parse_args()
    build(args.destination, args.weights)
