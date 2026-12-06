# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows CLI and GUI executables.

Build from the repository root:

    python -m pip install pyinstaller
    python -m PyInstaller packaging/windows/tracetopt.spec --clean --noconfirm

The result is dist/tracetopt.exe (console) and dist/tracetopt-gui.exe (windowed).
Exporters are listed as hidden imports so a future lazy import cannot silently
drop them from either bundle. The GUI also carries the visualizer page and the
sample topology.
"""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 - SPECPATH is provided by PyInstaller
SRC = ROOT / "src"
HIDDEN = [
    "tracetopt.exporters",
    "tracetopt.exporters.manifest",
    "tracetopt.exporters.ios_bundle",
    "tracetopt.exporters.json_bundle",
]

cli_analysis = Analysis(  # noqa: F821 - PyInstaller injects these names
    [str(ROOT / "packaging" / "windows" / "entry.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=[],
    hiddenimports=HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "doctest"],
    noarchive=False,
    optimize=0,
)
cli_pyz = PYZ(cli_analysis.pure)  # noqa: F821

cli_exe = EXE(  # noqa: F821
    cli_pyz,
    cli_analysis.scripts,
    cli_analysis.binaries,
    cli_analysis.datas,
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

gui_analysis = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "windows" / "gui_entry.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=[
        (str(ROOT / "web" / "topology_viewer.html"), "web"),
        (str(ROOT / "examples" / "sample_topology.json"), "examples"),
    ],
    hiddenimports=HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["unittest", "pydoc", "doctest"],
    noarchive=False,
    optimize=0,
)
gui_pyz = PYZ(gui_analysis.pure)  # noqa: F821

gui_exe = EXE(  # noqa: F821
    gui_pyz,
    gui_analysis.scripts,
    gui_analysis.binaries,
    gui_analysis.datas,
    [],
    name="tracetopt-gui",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
