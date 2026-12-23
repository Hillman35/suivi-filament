# Assemble l'application et Python : voir construire.sh
import os
root = os.path.dirname(SPECPATH)
app = os.path.join(root, "app")
version = open(os.path.join(root, "windows", "VERSION")).read().strip()
datas = [(os.path.join(root, "windows", "icone.png"), ".")]
for folder, _, names in os.walk(app):
    if "__pycache__" not in folder:
        datas += [(os.path.join(folder, n), os.path.relpath(folder, root)) for n in names if not n.endswith((".py", ".pyc"))]

a = Analysis([os.path.join(SPECPATH, "lanceur.py")], pathex=[root], datas=datas,
             hiddenimports=["pystray._darwin"], excludes=["tkinter", "numpy", "app.dsm_cgi"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="SuiviFilament", console=False, upx=False, target_arch="arm64")
BUNDLE(COLLECT(exe, a.binaries, a.datas, name="SuiviFilament", upx=False), name="Suivi filament.app",
       icon=os.path.join(SPECPATH, "build", "icone.icns"), bundle_identifier="fr.hillman35.suivi-filament", version=version,
       info_plist={"LSUIElement": True, "LSMinimumSystemVersion": "12.0", "CFBundleDisplayName": "Suivi filament",
                   "NSLocalNetworkUsageDescription": "Suivi filament lit l'état de votre imprimante Bambu Lab sur le réseau local."})
