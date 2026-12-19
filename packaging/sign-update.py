"""Sign a completed VA Toolkit release on the publisher's machine."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from update_service import RELEASE_PUBLIC_KEY, SIGNATURE_FILE, _verify_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--key', type=Path, required=True, help='Publisher-only Ed25519 PEM key')
    args = parser.parse_args()

    key = load_pem_private_key(args.key.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey) or key.public_key().public_bytes_raw() != RELEASE_PUBLIC_KEY:
        raise SystemExit('The signing key does not match the client public key.')
    raw = args.manifest.read_bytes()
    signature = key.sign(raw)
    _, filename, size, expected = _verify_manifest(raw, signature)
    digest = sha256()
    with (args.manifest.parent / filename).open('rb') as source:
        if source.seek(0, 2) != size:
            raise SystemExit('ZIP size differs from the release manifest.')
        source.seek(0)
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise SystemExit('ZIP SHA-256 differs from the release manifest.')
    with (args.manifest.parent / SIGNATURE_FILE).open('xb') as target:
        target.write(signature)


if __name__ == '__main__':
    main()
