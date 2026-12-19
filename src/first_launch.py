"""Open the introduction once for each portable installation and version."""

from hashlib import sha256
from os.path import normcase
from pathlib import Path


INTRO_URL = 'https://8.136.193.85:8443/s/787wkdv6/'


def open_on_first_launch(executable, version, state_dir, open_intro):
    """Claim the launch before opening the browser, and retry if opening fails."""
    try:
        target = normcase(str(Path(executable).resolve()))
        key = sha256(f'{version}\n{target}'.encode('utf-8')).hexdigest()
        state_dir.mkdir(parents=True, exist_ok=True)
        marker = state_dir / key
        with marker.open('xb'):
            pass
    except OSError:
        return False

    opened = False
    try:
        opened = bool(open_intro())
    finally:
        if not opened:
            marker.unlink(missing_ok=True)
    return opened
