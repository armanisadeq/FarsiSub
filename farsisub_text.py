"""Persian substitutions, phrase grouping and silence-aware subtitle timing."""
import re
import wave
from array import array
from pathlib import Path

VOCAB = Path(__file__).with_name("FarsiSub-vocabulary.txt")
LIMIT = 4

def normalize(s):
    return " ".join(s.translate(str.maketrans("يك", "یک")).split())

def glossary(path=VOCAB):
    terms = {}
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(),1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition("=")
        if not key.strip() or not value.strip():
            raise ValueError(f"Check vocabulary line {number}. Use recognized phrase = preferred spelling")
        terms[normalize(key)] = normalize(value)
    if not terms:
        return normalize
    pattern = re.compile(r"(?<![\w\u200c])(?:"+"|".join(re.escape(k) for k in sorted(terms,key=len,reverse=True))+r")(?![\w\u200c])")
    return lambda s: pattern.sub(lambda m:terms[m[0]],normalize(s))

def groups(words):
    # Minimize awkward breaks, especially immediately after a conjunction.
    n = len(words)
    costs = [0]*(n+1)
    ends = {}
    for i in reversed(range(n)):
        choices = []
        for j in range(i+1,min(i+LIMIT,n)+1):
            last = words[j-1]
            score = 5 + (LIMIT-(j-i))**2 * .35
            if j-i==1 and n>1:
                score += 5
            if last in ("و","یه","به","از","در","با","که","برای","یا"):
                score += 6
            if j<n and words[j]=="و":
                score += 4
            if j<n and words[j] in ("خب","یعنی"):
                score -= 2
            choices.append((score+costs[j],j))
            if last.endswith(("،","؛",".","؟","!",",")):
                break
        costs[i],ends[i] = min(choices)
    i = 0
    while i<n:
        yield " ".join(words[i:ends[i]])
        i = ends[i]

def pauses(path):
    # Resolve renders 16-bit PCM. Track quiet stretches without loading the WAV.
    gaps = []
    with wave.open(str(path)) as f:
        if f.getsampwidth()!=2:
            return []
        step = f.getframerate()//50
        start = None
        at = 0
        while data := f.readframes(step):
            samples = array("h",data)[::f.getnchannels()*4]
            quiet = sum(abs(v) for v in samples) < 280*len(samples)
            if quiet and start is None:
                start = at
            if not quiet and start is not None:
                if at-start>=140:
                    gaps.append((start,at))
                start = None
            at += 20
    return gaps

def stamp(ms):
    s,ms=divmod(ms,1000)
    m,s=divmod(s,60)
    h,m=divmod(m,60)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def millis(stamp):
    h,m,s,ms=map(int,re.split("[:,]",stamp))
    return ((h*60+m)*60+s)*1000+ms

def format_srt(raw, audio, fps=25):
    from bisect import bisect_left
    correct = glossary()
    gaps = pauses(audio)
    times = [end-40 for start,end in gaps]
    output = []
    last = 0
    for block in re.split(r"\n\s*\n",raw.strip()):
        if not block:
            continue
        _, timing, text = block.split("\n",2)
        start,end = map(millis,timing.split(" --> "))
        parts = list(groups(correct(text).split()))
        if not parts:
            continue
        # Whisper can attach leading silence to a sentence. Keep 40 ms of lead-in.
        index = bisect_left(times,start)
        if index < len(gaps) and gaps[index][0] <= start and times[index] <= end-450:
            start = times[index]
        first = max(last,round(start*fps/1000))
        final = round(end*fps/1000)
        if final-first<len(parts):
            raise ValueError("Too many words for the available frames.")
        weights = [sum(len(w)**.65 for w in part.split()) for part in parts]
        total = sum(weights)
        cursor = first
        anchor, remaining = first, total
        weight = 0
        for i,part in enumerate(parts):
            weight += weights[i]
            cut = final
            left = len(parts)-i-1
            if left:
                ideal = (anchor+(final-anchor)*weight/remaining)*1000/fps
                k = bisect_left(times,ideal)
                minimum = min(round(fps*.45),(final-cursor)//(left+1))
                lo,hi = cursor+minimum,final-minimum*left
                options = [v for v in times[max(0,k-1):k+1] if abs(v-ideal)<550 and lo<=round(v*fps/1000)<=hi]
                split = min(options,key=lambda v:abs(v-ideal),default=ideal)
                cut = max(lo,min(hi,round(split*fps/1000)))
                if options:
                    anchor, remaining = cut, remaining-weight
                    weight = 0
            a,b = (stamp(round(v*1000/fps)) for v in (cursor,cut))
            output.append(f"{len(output)+1}\n{a} --> {b}\n{part}\n\n")
            cursor = cut
        last = final
    return "".join(output)
