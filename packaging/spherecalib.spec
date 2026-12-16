# PyInstaller spec for SphereCalib.  Build with:  packaging\build.ps1
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"

a = Analysis(
    [str(Path(SPECPATH) / "launcher.py")],
    pathex=[str(SRC)],
    datas=[
        # static/ includes vendor/plotly.min.js, copied in by build.ps1
        (str(SRC / "spherecalib" / "static"), "spherecalib/static"),
        (str(ROOT / "config.example.json"), "."),
        (str(ROOT / "LICENSE"), "."),
    ],
    hiddenimports=collect_submodules("uvicorn"),
    excludes=[
        "plotly",        # only plotly.min.js is needed; it is vendored into static/
        "tkinter",
        "matplotlib",
        "IPython",
        "pytest",
        "respx",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SphereCalib",
    console=True,        # shows the server log; closing the window stops the app
    upx=False,           # UPX-packed binaries trigger antivirus false positives
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="SphereCalib",
    upx=False,
)
