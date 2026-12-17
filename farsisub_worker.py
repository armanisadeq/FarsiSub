"""FarsiSub local worker. Uses the same transcription engine as Transcribe.cmd."""
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
import queue
import threading
from farsisub_text import format_srt
from app import Job, AUTO, MODEL

def main(source, output):
    window = tk.Tk()
    window.title("FarsiSub")
    window.geometry("420x154")
    window.resizable(False, False)
    window.attributes("-topmost", True)
    events = queue.Queue()
    job = Job(lambda *args: events.put(args))
    status = ttk.Label(window, text="Loading Persian Whisper…", font=("Segoe UI", 12))
    status.pack(pady=(18, 12))
    bar = ttk.Progressbar(window, length=356)
    bar.pack()
    def cancel():
        job.stop()
        status.config(text="Cancelling…")
    ttk.Button(window, text="Cancel", command=cancel).pack(pady=14)
    window.protocol("WM_DELETE_WINDOW", cancel)
    result = []
    def work():
        try:
            data = job.transcribe(source, MODEL, "fa", AUTO, lambda raw,wav: format_srt(raw,wav,float(sys.argv[3])))
            if not job.cancelled:
                output.write_text(data["srt"], encoding="utf-8")
            result.append(2 if job.cancelled else 0)
        except InterruptedError:
            result.append(2)
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            result.append(1)
    def tick():
        while not events.empty():
            kind, value = events.get()
            if kind == "progress":
                bar.config(value=value)
            else:
                status.config(text=value)
        if result:
            window.destroy()
        else:
            window.after(100, tick)
    threading.Thread(target=work, daemon=True).start()
    tick()
    window.mainloop()
    return result[0]

if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))


