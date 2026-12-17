from pathlib import Path
import hashlib, subprocess, zipfile

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "models/ggml-persian-v3-turbo.bin"
RELEASE = "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/"
ASSETS = {
    "Persian": (MODEL.with_suffix(".bin.part"), 1624555275,
        "bca7276dbf3be1a99dd4d40e4fa91b0d2de1ebca54abdb61084d103c19dd7c83",
        "https://huggingface.co/givia/whisper-large-v3-turbo-persian/resolve/e817c3218df7ef652590f3e53b9035ab8f2c5fb2/" + MODEL.name),
    "cpu": (ROOT/"cpu.zip", 9168428,
        "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b",
        RELEASE+"whisper-bin-x64.zip"),
    "cuda": (ROOT/"engine.zip", 735571214,
        "34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039",
        RELEASE+"whisper-bin-win-cuda-12.4.0-x64.zip")
}

def cli(kind):
    return next((ROOT/kind).rglob("whisper-cli.exe"), None)

def install(kind, download=False):
    if MODEL.exists() if kind == "Persian" else cli(kind):
        return True
    path, size, digest, url = ASSETS[kind]
    path.parent.mkdir(exist_ok=True)
    if not path.exists() or path.stat().st_size != size:
        if not download:
            return False
        subprocess.run(["curl.exe","-fL","--retry","4","-C","-",url,"-o",str(path)],check=True)
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Checksum mismatch. Remove {path} and retry setup.")
    if kind == "Persian":
        path.rename(MODEL)
    else:
        with zipfile.ZipFile(path) as z:
            z.extractall(ROOT/kind)
    return True

if __name__ == "__main__":
    for key in ("cpu","Persian","cuda"):
        print("Checking",key,flush=True)
        install(key, True)
