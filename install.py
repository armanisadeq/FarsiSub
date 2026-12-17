import os, sys, shutil, tkinter
from pathlib import Path
from assets import ROOT, install

def register():
    dest = Path(os.environ["APPDATA"]) / "Blackmagic Design/DaVinci Resolve/Support/Fusion/Scripts/Edit/FarsiSub.py"
    if dest.exists() and "FarsiSub Edit menu entry" not in dest.read_text("utf8"):
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    config = f"PLUGIN_PATH = {str(ROOT / 'farsisub_resolve.py')!r}\nPYTHON_PATH = {sys.executable!r}\n"
    dest.write_text(config + (ROOT / 'FarsiSub.py').read_text('utf8'), encoding='utf8')
    print("Installed. Restart Resolve.")

if __name__ == "__main__":
    if sys.version_info < (3,11) or not shutil.which("ffmpeg") or not shutil.which("curl.exe"):
        sys.exit("Install Python 3.11+, FFmpeg and curl.exe on PATH first.")
    for key in ("cpu","Persian"):
        print("Checking",key,flush=True)
        install(key, True)
    register()
