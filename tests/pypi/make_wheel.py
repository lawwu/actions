"""Write a minimal pure-Python wheel for the PyPI publishing smoke test."""

import base64
import hashlib
import sys
import zipfile
from pathlib import Path

NAME, VERSION = 'lawwu_actions_smoke', '0.0.0'
DIST_INFO = f'{NAME}-{VERSION}.dist-info'
FILES = {
    f'{NAME}/__init__.py': '',
    f'{DIST_INFO}/METADATA': (
        'Metadata-Version: 2.1\n'
        f'Name: {NAME}\n'
        f'Version: {VERSION}\n'
        'Summary: Smoke-test distribution for lawwu/actions publish-pypi\n'
        'Description-Content-Type: text/plain\n\n'
        'Never published to a public index.\n'
    ),
    f'{DIST_INFO}/WHEEL': (
        'Wheel-Version: 1.0\nGenerator: make_wheel.py\n'
        'Root-Is-Purelib: true\nTag: py3-none-any\n'
    ),
}


def record_line(path: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=')
    return f'{path},sha256={digest.decode()},{len(data)}\n'


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wheel = out / f'{NAME}-{VERSION}-py3-none-any.whl'
    record = ''
    with zipfile.ZipFile(wheel, 'w', zipfile.ZIP_DEFLATED) as zf:
        for path, text in FILES.items():
            data = text.encode()
            zf.writestr(path, data)
            record += record_line(path, data)
        record += f'{DIST_INFO}/RECORD,,\n'
        zf.writestr(f'{DIST_INFO}/RECORD', record)
    print(wheel)


if __name__ == '__main__':
    main(sys.argv[1])
