# knightrock.spec
import os
from pathlib import Path

spec_path = Path(SPECPATH).resolve()
project_root = spec_path if spec_path.is_dir() else spec_path.parent

a = Analysis(
    [str(project_root / "main.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=[
        (str(project_root / "assets"), "assets"),
        (str(project_root / "data"), "data"),
    ],
    hiddenimports=["pytmx", "pygame"],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
)

# GNU strip corrupts Windows PE binaries (VC runtime and api-ms-win-* UCRT
# stubs); the packaged exe then fails to load before any Python code runs, and
# a windowed build shows a modal error dialog no CI runner can dismiss.
strip = os.name != "nt"

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="knightrock",
    debug=False,
    strip=strip,
    upx=False,
    console=os.environ.get("KNIGHTROCK_CONSOLE") == "1",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="knightrock",
    strip=strip,
    upx=False,
)
