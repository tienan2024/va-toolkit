"""Public OTA verification must cover the signed bytes at each public address."""
import hashlib
from io import BytesIO
from pathlib import Path
import runpy
from unittest.mock import patch

import pytest


def test_public_zip_checks_ranges_and_retries_truncated_blocks():
    publisher = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'packaging' / 'publish-release.py'))
    verify = publisher['verify_public_zip']
    url = publisher['BASE'] + '/1.0.0/example.zip'
    data = b'A' * (4 * 1024 * 1024) + b'last'
    expected = hashlib.sha256(data).hexdigest()
    seen = []
    bad_range = False

    def request(req, timeout):
        assert req.full_url == url
        start, end = map(int, req.get_header('Range').split('=')[1].split('-'))
        seen.append(start)
        block = data[start:end+1]
        # Simulate a temporary interruption before the final bytes arrive.
        payload = BytesIO(block[:-1] if start and seen.count(start) == 1 else block)
        payload.status = 206
        payload.headers = {'Content-Range': f'bytes {start}-{end}/{len(data)+int(bad_range)}',
                           'Content-Length': str(len(block))}
        return payload

    with patch.dict(verify.__globals__, {'build_opener': lambda _: type('Opener', (), {'open': staticmethod(request)})}), \
            patch('time.sleep'):
        verify(url, len(data), expected)
        assert sorted(seen) == [0, 4194304, 4194304]
        with pytest.raises(SystemExit, match='hash mismatch'):
            verify(url, len(data), '0'*64)
        bad_range = True
        with pytest.raises(SystemExit, match='Unexpected HTTPS range'):
            verify(url, len(data), expected)
