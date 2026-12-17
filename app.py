import os
import queue
import re
import subprocess
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from assets import ROOT, MODEL, cli, install, ASSETS

LANG = {"Persian · فارسی":"fa", "Detect language":"auto", "English":"en", "Arabic":"ar", "Turkish":"tr", "French":"fr", "German":"de", "Spanish":"es"}
DEFAULT = "Givia · Persian Turbo"
AUTO = "Auto · prefer CUDA"

class Job:
    def __init__(self, report):
        self.report = report
        self.cancelled = False
        self.process = None

    def stop(self):
        self.cancelled = True
        if self.process and self.process.poll() is None:
            self.process.kill()

    def run(self, args, folder):
        if self.cancelled:
            raise InterruptedError()
        log = []
        with subprocess.Popen(args, cwd=folder, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                              creationflags=subprocess.CREATE_NO_WINDOW) as p:
            self.process = p
            if self.cancelled:
                p.kill()
            for line in p.stdout:
                log.append(line.strip())
                log = log[-20:]
                match = re.search(r"progress\s*=\s*(\d+)%", line)
                if match:
                    self.report("progress", int(match[1]))
                if "using CUDA" in line or "using device" in line:
                    self.report("status", "Transcribing locally · NVIDIA CUDA")
            p.wait()
            self.process = None
            if self.cancelled:
                raise InterruptedError()
            if p.returncode:
                raise RuntimeError("\n".join(log) or f"Exit code {p.returncode}")

    def transcribe(self, source, model, language, device, subtitle_filter=None):
        if model == MODEL and not install("Persian"):
            raise ValueError("Persian weights are still missing. Wait for the download or run Setup.cmd.")
        if not model.is_file():
            raise ValueError("Choose a local whisper.cpp .bin file.")
        use_gpu = device != "CPU" and install("cuda")
        if not use_gpu and not install("cpu"):
            raise ValueError("Run Setup.cmd to install whisper.cpp.")
        with tempfile.TemporaryDirectory() as tmp:
            self.report("status","Preparing 16 kHz audio…")
            self.run(["ffmpeg","-nostdin","-v","error","-i",source,"-map","0:a:0","-ac","1",
                      "-ar","16000","-c:a","pcm_s16le","audio.wav"],tmp)
            args = ["-m",model,"-f","audio.wav","-l",language,"-bs","1","-bo","1","-pp",
                    "-of","result","-osrt","-ovtt","-otxt"]
            self.report("status","Transcribing locally · "+("CUDA" if use_gpu else "CPU"))
            try:
                self.run([cli("cuda" if use_gpu else "cpu"),*args],tmp)
            except (RuntimeError,OSError) as exc:
                if isinstance(exc,InterruptedError) or not use_gpu or not cli("cpu"):
                    raise
                self.report("status","CUDA failed · retrying on CPU")
                self.run([cli("cpu"),*args,"-ng"],tmp)
            result = {ext: (Path(tmp)/("result."+ext)).read_text(encoding="utf-8-sig")
                    for ext in ("txt","srt","vtt")}
            if subtitle_filter:
                result["srt"] = subtitle_filter(result["srt"],Path(tmp)/"audio.wav")
            return result

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Subtitle  /  Local transcription")
        self.geometry("890x710")
        self.minsize(760,610)
        self.configure(bg="#f3f5f8",padx=28,pady=20)
        self.option_add("*Font","{Segoe UI} 11")
        self.events = queue.Queue()
        self.job = None
        self.source = ""
        self.results = {}
        self.models = {DEFAULT:MODEL}
        self.models.update({p.name:p for p in (ROOT/"models").glob("*.bin") if p!=MODEL})
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".",background="#f3f5f8",foreground="#18273e",font=("Segoe UI",11))
        style.configure("TButton",padding=(12,7),background="#e2e8ef",borderwidth=0)
        style.map("TButton",background=[("active","#cbd7e3")])
        style.configure("Go.TButton",background="#006d60",foreground="white")
        style.map("Go.TButton",background=[("disabled","#829997"),("active","#005349")])
        style.configure("TCombobox",padding=5)
        style.configure("Horizontal.TProgressbar",background="#008874",troughcolor="#dee4eb")
        def row():
            f=ttk.Frame(self)
            f.pack(fill="x",pady=6)
            return f
        top=row()
        ttk.Label(top,text="Transcribe",font=("Segoe UI",22,"bold")).pack(side="left")
        ttk.Label(top,text="●  Local processing",foreground="#006d60").pack(side="right")
        f=row()
        self.pick=ttk.Button(f,text="Open audio or video",command=self.choose)
        self.pick.pack(side="left")
        self.filename=ttk.Label(f,text="No file selected",foreground="#52637b")
        self.filename.pack(side="left",padx=14)
        f=row()
        def combo(label,items,width):
            col=ttk.Frame(f)
            col.pack(side="left",padx=(0,12))
            ttk.Label(col,text=label,font=("Segoe UI",10,"bold")).pack(anchor="w",pady=3)
            box=ttk.Combobox(col,values=list(items),state="readonly",width=width)
            box.current(0)
            box.pack()
            return box
        self.model=combo("Whisper model",self.models,26)
        self.lang=combo("Language",LANG,17)
        self.device=combo("Processor",[AUTO,"CPU"],18)
        self.add=ttk.Button(f,text="Load .bin",command=self.load)
        self.add.pack(side="left",anchor="s")
        self.assets=ttk.Label(self,foreground="#52637b",font=("Segoe UI",10))
        self.assets.pack(anchor="w")
        f=row()
        self.go=ttk.Button(f,text="Transcribe",style="Go.TButton",command=self.start)
        self.go.pack(side="left")
        self.cancel=ttk.Button(f,text="Cancel",state="disabled",command=lambda:self.job.stop())
        self.cancel.pack(side="left",padx=8)
        self.status=ttk.Label(f,text="Ready")
        self.status.pack(side="left",padx=5)
        self.bar=ttk.Progressbar(self)
        self.bar.pack(fill="x",pady=6)
        f=row()
        ttk.Label(f,text="Preview",font=("Segoe UI",13,"bold")).pack(side="left")
        self.format=ttk.Combobox(f,values=["TXT","SRT","VTT"],width=7,state="readonly")
        self.format.current(0)
        self.format.pack(side="left",padx=12)
        self.format.bind("<<ComboboxSelected>>",self.preview)
        self.save=ttk.Button(f,text="Save as…",state="disabled",command=self.export)
        self.save.pack(side="right")
        self.copy=ttk.Button(f,text="Copy",state="disabled",command=self.clip)
        self.copy.pack(side="right",padx=8)
        body=ttk.Frame(self)
        body.pack(fill="both",expand=True,pady=6)
        scroll=ttk.Scrollbar(body)
        scroll.pack(side="right",fill="y")
        self.text=tk.Text(body,wrap="word",relief="flat",padx=16,pady=14,font=("Tahoma",13),
                          spacing3=6,yscrollcommand=scroll.set,state="disabled")
        self.text.pack(fill="both",expand=True)
        scroll.config(command=self.text.yview)
        self.text.tag_configure("rtl",justify="right")
        self.protocol("WM_DELETE_WINDOW",self.close)
        self.poll()
        self.refresh()

    def refresh(self):
        info=[]
        for key,(path,size,*_) in ASSETS.items():
            ready=MODEL.exists() if key=="Persian" else cli(key)
            pct=(path.stat().st_size*100//size) if path.exists() else 0
            info.append(f"{key.upper() if key!='Persian' else key}  "+("ready" if ready else f"{pct}% downloaded"))
        self.assets.config(text="      •      ".join(info))
        self.refresh_id=self.after(2500,self.refresh)

    def choose(self):
        path=filedialog.askopenfilename(title="Open media")
        if path:
            self.source=path
            self.filename.config(text=Path(path).name)

    def load(self):
        path=filedialog.askopenfilename(filetypes=[("Whisper GGML","*.bin")])
        if path:
            self.models[Path(path).name]=Path(path)
            self.model.config(values=list(self.models))
            self.model.set(Path(path).name)

    def start(self):
        if not self.source:
            self.choose()
            if not self.source:
                return
        args=(self.source,self.models[self.model.get()],LANG[self.lang.get()],self.device.get())
        self.job=Job(lambda *event:self.events.put(event))
        self.bar.config(value=0)
        self.status.config(text="Checking local files…")
        self.busy(True)
        def work():
            try:
                self.events.put(("done",self.job.transcribe(*args)))
            except InterruptedError:
                self.events.put(("cancel","Cancelled"))
            except Exception as exc:
                self.events.put(("error",str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def busy(self,flag):
        for widget in (self.go,self.pick,self.add):
            widget.config(state="disabled" if flag else "normal")
        for widget in (self.lang,self.device,self.model):
            widget.config(state="disabled" if flag else "readonly")
        self.cancel.config(state="normal" if flag else "disabled")

    def poll(self):
        while not self.events.empty():
            kind,value=self.events.get()
            if kind=="progress":
                self.bar.config(value=value)
            elif kind=="status":
                self.status.config(text=value)
            else:
                self.job=None
                self.busy(False)
                if kind=="done":
                    self.results=value
                    self.origin=Path(self.source)
                    self.preview()
                    self.copy.config(state="normal")
                    self.save.config(state="normal")
                    self.bar.config(value=100)
                    self.status.config(text="Complete" if value["txt"].strip() else "No speech detected")
                else:
                    self.status.config(text="Failed" if kind=="error" else value)
                    if kind=="error":
                        messagebox.showerror("Transcription",value)
        self.poll_id=self.after(100,self.poll)

    def content(self):
        return self.results.get(self.format.get().lower(),"")
    def preview(self,*_):
        self.text.config(state="normal")
        self.text.delete("1.0","end")
        data=self.content()
        self.text.insert("end",data,"rtl" if re.search("[\u0600-\u06ff]",data) else "")
        self.text.config(state="disabled")
    def clip(self):
        self.clipboard_clear()
        self.clipboard_append(self.content())
    def export(self):
        ext="."+self.format.get().lower()
        path=filedialog.asksaveasfilename(initialdir=self.origin.parent,initialfile=self.origin.stem+ext,
            defaultextension=ext,filetypes=[(self.format.get(),"*"+ext)])
        if path:
            try:
                Path(path).write_text(self.content(),encoding="utf-8",newline="\n")
            except OSError as exc:
                messagebox.showerror("Save",str(exc))
    def close(self):
        if self.job:
            self.job.stop()
        self.after_cancel(self.poll_id)
        self.after_cancel(self.refresh_id)
        self.destroy()

if __name__=="__main__":
    App().mainloop()


