"""FarsiSub for Resolve Studio 21.2 on Windows."""
import ctypes
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid
import wave

ROOT = Path(__file__).resolve().parent
PYTHON = Path(WORKER_PYTHON)
SUB = "subtitle"

def require(ok, message):
    if not ok:
        raise RuntimeError(message)

def selection(t):
    marks = t.GetMarkInOut()
    mark = marks.get("audio") or marks.get("video") or {}
    require("in" in mark and "out" in mark, "Set both timeline In and Out points with I and O.")
    base = int(t.GetStartFrame())
    a, b = base + int(mark["in"]), base + int(mark["out"])
    require(base <= a <= b < t.GetEndFrame(), "Set both marks inside the timeline.")
    rate = float(str(t.GetSetting("timelineFrameRate")).split()[0])
    fps = {23.976:24000/1001,29.97:30000/1001,59.94:60000/1001,47.952:48000/1001,119.88:120000/1001}.get(rate,rate)
    return a, b, fps

def restore_marks(t, marks):
    if t.GetMarkInOut() == marks:
        return
    t.ClearMarkInOut()
    for kind, pair in marks.items():
        if "in" in pair and "out" in pair:
            t.SetMarkInOut(pair["in"],pair["out"],kind)

def render(r, p, t, folder, a, b, fps):
    require(not p.IsRenderingInProgress(), "Wait for the current render to finish.")
    preset = "FarsiSub-" + uuid.uuid4().hex[:12]
    marks = t.GetMarkInOut()
    mode = p.GetCurrentRenderMode()
    saved = False
    job = None
    try:
        require(r.OpenPage("deliver"), "Could not open Deliver.")
        time.sleep(1)
        saved = p.SaveAsNewRenderPreset(preset)
        require(saved, "Could not back up Deliver settings.")
        if p.GetCurrentRenderMode() != 1:
            require(p.SetCurrentRenderMode(1), "Could not select single clip mode.")
        settings = dict(ExportVideo=False, ExportAudio=True, ExportSubtitle=False,
            AudioFormat="wav", AudioCodec="lpcm", AudioBitDepth=16, AudioSampleRate=48000,
            SelectAllFrames=False, MarkIn=a, MarkOut=b, TargetDir=str(folder),
            CustomName="FarsiSub", UseUniqueFilenames=False)
        require(p.SetRenderSettings(settings), "Could not configure WAV audio.")
        job = p.AddRenderJob()
        require(job, "Could not queue the audio export.")
        info = next(x for x in p.GetRenderJobList() if x["JobId"] == job)
        require((info["MarkIn"],info["MarkOut"]) == (a,b) and not info["IsExportVideo"]
                and info["IsExportAudio"] and Path(info["TargetDir"]) == folder
                and info["OutputFilename"].lower().endswith(".wav"), "Resolve did not accept the requested audio range.")
        time.sleep(.6)
        require(p.StartRendering([job], False), "Could not start the WAV render. Check the timeline audio output bus.")
        while p.IsRenderingInProgress():
            time.sleep(.25)
        state = p.GetRenderJobStatus(job)
        require(state.get("JobStatus") == "Complete", "Audio export stopped. " + str(state))
        path = folder / info["OutputFilename"]
        with wave.open(str(path)) as f:
            length = f.getnframes()/f.getframerate()
        require(abs(length-(b-a+1)/fps) <= 1/fps+.003, "WAV duration differs from the marked range.")
        return path
    finally:
        if job and not p.IsRenderingInProgress():
            p.DeleteRenderJob(job)
        restored = True
        if saved:
            p.SetCurrentRenderMode(mode)
            restored = p.LoadRenderPreset(preset)
            if restored:
                p.DeleteRenderPreset(preset)
        r.OpenPage("edit")
        restore_marks(t, marks)
        require(restored, "Restore your Deliver settings with preset " + preset)

def items(t):
    return [i for n in range(1,t.GetTrackCount(SUB)+1) for i in t.GetItemListInTrack(SUB,n)]

def destination(t,a,b):
    count = t.GetTrackCount(SUB)
    if not count:
        return 1,[]
    active = [k for k in range(1,count+1) if t.GetIsTrackEnabled(SUB,k)]
    require(len(active)==1, "Enable one subtitle track to choose the FarsiSub destination.")
    n = active[0]
    require(not t.GetIsTrackLocked(SUB,n), f"Unlock ST{n} before running FarsiSub.")
    old = [i for i in t.GetItemListInTrack(SUB,n) if i.GetStart()<=b and i.GetEnd()>a]
    require(all(i.GetStart()>=a and i.GetEnd()<=b+1 for i in old),
            f"A caption on ST{n} crosses a selection edge. Adjust I/O to include complete captions.")
    return n,old

def signature(old):
    return sorted((i.GetUniqueId(),i.GetStart(),i.GetEnd(),i.GetName()) for i in old)

def insert(p,t,path,a,b,fps):
    stamps = re.findall(r"(?m)^(\d+):(\d+):(\d+),(\d+) --> ",path.read_text(encoding="utf-8-sig"))
    require(stamps, "No speech detected in the selected audio.")
    h,m,s,ms = map(int,stamps[0])
    target = a + round((3600*h+60*m+s+ms/1000)*fps)
    require(target <= b, "The first subtitle falls outside the selection.")
    n,old = destination(t,a,b)
    pool = p.GetMediaPool()
    imported = pool.ImportMedia([str(path)])
    require(imported, "Resolve could not import the SRT.")
    previous = {i.GetUniqueId() for i in items(t)}
    created = not t.GetTrackCount(SUB)
    if created:
        require(t.AddTrack(SUB), "Could not create the first subtitle track.")
        t.SetTrackName(SUB,n,"FarsiSub")
    added = []
    parked = False
    try:
        # Resolve appends SRTs at the end, sometimes on ST1.
        pool.AppendToTimeline([imported[0]])
        added = sorted([i for i in items(t) if i.GetUniqueId() not in previous], key=lambda i:i.GetStart())
        require(len(added)==len(stamps), "Resolve did not import every subtitle.")
        if old:
            origin = min(i.GetStart() for i in old)
            spare = max(t.GetEndFrame(),max(i.GetEnd() for i in items(t)))+1
            require(t.MoveItems(old,{"trackIndex":n,"startFrame":spare},False), "Could not stage existing captions.")
            parked = True
        pos = {"trackIndex":n,"startFrame":target}
        if added[0].GetStart()!=target or added[0].GetPosition()["trackIndex"]!=n:
            require(t.MoveItems(added,pos,False), "Could not move captions. Check subtitle track locks.")
        for cue in added:
            if cue.GetStart() <= b and cue.GetEnd() > b+1:
                cue.SetEnd(b+1,False,False)
        require(added[0].GetStart()==target and all(i.GetPosition()["trackIndex"]==n and
                a<=i.GetStart()<i.GetEnd()<=b+1 and 1<=len(i.GetName().split())<=4 for i in added),
                "Caption placement or word limit check failed.")
        if not t.GetIsTrackEnabled(SUB,n):
            require(t.SetTrackEnable(SUB,n,True),"Cannot enable subtitles.")
        if parked:
            require(t.DeleteClips(old,False),"Could not replace the previous captions.")
        return len(added), n
    except Exception:
        if added:
            t.DeleteClips(added,False)
        if parked:
            require(t.MoveItems(old,{"trackIndex":n,"startFrame":origin},False),
                    "Could not restore existing captions. Check the end of the timeline.")
        if created and not t.GetItemListInTrack(SUB,n):
            t.DeleteTrack(SUB,n)
        raise


def run(r):
    require(r and r.GetCurrentPage()=="edit", "Open the Edit page first.")
    manager = r.GetProjectManager()
    p = manager.GetCurrentProject()
    t = p and p.GetCurrentTimeline()
    require(t, "Open a timeline first.")
    uid = t.GetUniqueId()
    a,b,fps = selection(t)
    dest,existing = destination(t,a,b)
    snapshot = signature(existing)
    if existing and ctypes.windll.user32.MessageBoxW(None,
            f"Replace {len(existing)} captions inside the marked range on ST{dest}?",
            "FarsiSub",0x40000|0x100|0x24)!=6:
        return "Cancelled."
    require(PYTHON.exists(), "Local Python is missing.")
    with tempfile.TemporaryDirectory(prefix="FarsiSub-") as directory:
        folder = Path(directory)
        audio = render(r,p,t,folder,a,b,fps)
        output = ROOT/"FarsiSub Captions"
        output.mkdir(exist_ok=True)
        srt = output/("FarsiSub_"+time.strftime("%Y%m%d_%H%M%S")+"_"+uuid.uuid4().hex[:6]+".srt")
        env = os.environ.copy()
        for key in ("PYTHONHOME","PYTHONPATH"):
            env.pop(key,None)
        env["PYTHONUTF8"]="1"
        proc = subprocess.run([PYTHON,ROOT/"farsisub_worker.py",audio,srt,str(fps)],cwd=ROOT,
            capture_output=True,encoding="utf-8",errors="replace",env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.returncode==2:
            return "Cancelled."
        require(proc.returncode==0, proc.stderr[-1200:] or "Transcription failed.")
    if not srt.read_text(encoding="utf-8").strip():
        srt.unlink()
        return "No speech detected."
    current = manager.GetCurrentProject()
    active = current and current.GetCurrentTimeline()
    try:
        require(active and active.GetUniqueId()==uid and selection(active)==(a,b,fps),
                "Timeline or marks changed. No subtitles added.")
        require(r.OpenPage("edit"), "Could not return to Edit.")
        track,now = destination(active,a,b)
        require(track==dest and signature(now)==snapshot,"Subtitle track changed. No captions replaced.")
        marks = active.GetMarkInOut()
        try:
            count,track = insert(current,active,srt,a,b,fps)
        finally:
            restore_marks(active, marks)
    except Exception as exc:
        raise RuntimeError(f"{exc}\n\nSRT saved at {srt}") from exc
    return f"Added {count} captions to ST{track}.\n\n{srt}"

def main(r):
    try:
        message,icon = run(r),64
    except Exception as exc:
        message,icon = str(exc),16
    ctypes.windll.user32.MessageBoxW(None,message,"FarsiSub",icon|0x40000)

