# Assemble l'application et Python dans un dossier : voir construire.ps1
import os
root = os.path.dirname(SPECPATH)
app = os.path.join(root, "app")
datas = [(os.path.join(SPECPATH, "icone.png"), ".")]
for folder, _, names in os.walk(app):
    if "__pycache__" not in folder:
        datas += [(os.path.join(folder, n), os.path.relpath(folder, root)) for n in names if not n.endswith((".py", ".pyc"))]

a = Analysis([os.path.join(SPECPATH, "lanceur.py")], pathex=[root], datas=datas,
             hiddenimports=["pystray._win32"], excludes=["tkinter", "numpy", "app.dsm_cgi"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="SuiviFilament", console=False, upx=False,
          icon=os.path.join(SPECPATH, "icone.ico"), version=os.path.join(SPECPATH, "build", "version.txt"))
COLLECT(exe, a.binaries, a.datas, name="SuiviFilament", upx=False)
