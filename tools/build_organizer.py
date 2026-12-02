#!/usr/bin/env python3
"""Build TDJ Organizer v2.5.10 CM ZIP using unchanged assets and current source.

Uses the existing v2.5.6 CM archive for unchanged third-party binary/assets.
The current repository's src/ supplies every Python, Lua and PowerShell app file.
"""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import tempfile
import hashlib

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'releases/TDJ_Organizer_2026R01_v2.5.6_MESSAGES_SINGLE_HEADER_CM.zip'
OUTPUT = ROOT / 'releases/TDJ_Organizer_2026R01_v2.5.10_SAFE_REPLAY_CLOSE_CM.zip'
RELEASE_NOTE = ROOT / 'docs/UPDATES_v2.5.10.md'


def main():
    if not BASE.is_file():
        raise FileNotFoundError(f'Missing baseline installer: {BASE}')
    note = RELEASE_NOTE.read_text(encoding='utf-8')
    updated = []
    with tempfile.NamedTemporaryFile(dir=str(OUTPUT.parent), suffix='.zip', delete=False) as tf:
        temp = Path(tf.name)
    try:
        with ZipFile(BASE) as old, ZipFile(temp, 'w', ZIP_DEFLATED, compresslevel=6) as dest:
            for entry in old.infolist():
                filename = entry.filename
                if entry.is_dir():
                    dest.writestr(entry, b'')
                    continue
                content = old.read(filename)
                if filename.startswith(('apps/lua/', 'apps/python/', 'content/')):
                    current = ROOT / 'src' / filename
                    if current.is_file():
                        content = current.read_bytes()
                        if filename.endswith(('.py', '.lua', '.ps1', '.ini')):
                            updated.append(filename)
                elif filename == 'README.txt':
                    content = ("TDJ Championship Edition — Organizer v2.5.10\r\n"
                               "Driver companion: v1.2\r\n"
                               "Install this ZIP through Content Manager.\r\n"
                               "Changes: safer Quick Replay window shutdown, more reliable\r\n"
                               "replay timeline/duration detection, dual-path network commands.\r\n"
                               "See README_v2.5.10.txt for full notes.\r\n").encode('utf-8')
                dest.writestr(entry, content)
            dest.writestr('README_v2.5.10.txt', note)
        if len(updated) < 10:
            raise RuntimeError(f'Only {len(updated)} source files found, refusing partial release')
        with ZipFile(temp) as z:
            assert z.testzip() is None
            assert 'apps/python/TDJRaceControl/quick_viewer/TDJ_QuickReplay.ps1' in z.namelist()
        temp.replace(OUTPUT)
        driver = ROOT / 'releases/TDJ_Driver_2026R01_v1.2_DUAL_CHANNEL_CM.zip'
        sums = ROOT / 'SHA256SUMS.txt'
        checksums = []
        for file in (OUTPUT, driver):
            if not file.is_file():
                raise FileNotFoundError(f'Missing release: {file}')
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            checksums.append(f'{digest}  releases/{file.name}')
        sums.write_text(chr(10).join(checksums) + chr(10), encoding='utf-8')
        print(f'Built {OUTPUT.name} ({OUTPUT.stat().st_size:,} bytes, {len(updated)} updated text files)')
    finally:
        if temp.exists():
            temp.unlink()

if __name__ == '__main__':
    main()