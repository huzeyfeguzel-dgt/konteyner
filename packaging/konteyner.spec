# PyInstaller spec: macOS'ta Konteyner.app, Windows'ta Konteyner\Konteyner.exe üretir.
#   pyinstaller --noconfirm packaging/konteyner.spec
# Uygulama ikonu PNG'den Pillow ile .icns/.ico'ya dönüştürülür (pip install pillow).
import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'^VERSION = "(.+)"', (ROOT / "konteyner.py").read_text(encoding="utf-8"),
                    re.M).group(1)
ICON = str(ROOT / "packaging" / "konteyner.png")

a = Analysis(
    [str(ROOT / "konteyner.py")],
    datas=[(str(ROOT / "icons"), "icons"), (str(ROOT / "konteyner.svg"), ".")],
    excludes=["tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Konteyner",
          console=False, icon=ICON)
coll = COLLECT(exe, a.binaries, a.datas, name="Konteyner")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Konteyner.app",
        icon=ICON,
        bundle_identifier="io.github.huzeyfeguzel-dgt.konteyner",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "Konteyner",
            "CFBundleShortVersionString": VERSION,
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,  # koyu mod desteği
            "LSApplicationCategoryType": "public.app-category.developer-tools",
        },
    )
