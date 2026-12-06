# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for a single-file Windows executable.

Build from the repository root:

    python -m pip install pyinstaller
    python -m PyInstaller packaging/windows/tracetopt.spec --clean --noconfirm

The result is dist/tracetopt.exe. The exporters are listed as hidden imports so
a future lazy import cannot silently drop them from the bundle.
"""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 - SPECPATH is provided by PyInstaller
SRC = ROOT / "src"
ENTRY = ROOT / "packaging" / "windows" / "entry.py"

a = Analysis(  # noqa: F821 - PyInstaller injects these names
    [str(ENTRY)],
    pathex=[str(SRC)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "tracetopt.exporters",
        "tracetopt.exporters.manifest",
        "tracetopt.exporters.ios_bundle",
        "tracetopt.exporters.json_bundle",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "doctest"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="tracetopt",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
