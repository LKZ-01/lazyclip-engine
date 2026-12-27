import audioop
import json
import math
import re
import wave

from .media import run, tool


def align_phrase(phrase, audio):
    """Trim quiet edges per phrase, preserving words assigned to a trailing pause."""
    if not phrase:
        return []
    start, end = phrase[0]["start"], phrase[-1]["end"]
    rate = audio.getframerate()
    audio.setpos(int(start * rate))
    data = audio.readframes(int((end - start) * rate))
    step = rate // 50 * 2
    active = [i for i in range(0, len(data), step) if audioop.rms(data[i:i+step], 2) >= 50]
    if not active:
        return []
    left = max(start, start + active[0] / (2 * rate) - .06)
    right = min(end, start + (active[-1] + step) / (2 * rate) + .12)
    scale = (right - left) / (end - start)
    return [{**c, "start": round(left + (c["start"] - start) * scale, 3),
             "end": round(left + (c["end"] - start) * scale, 3)} for c in phrase]


def read_cues(raw, wav, duration):
    cues = []
    phrase = []
    last = 0
    with wave.open(str(wav), "rb") as audio:
        rate = audio.getframerate()
        for item in raw["transcription"]:
            offsets = item["offsets"]
            start, end = float(offsets["from"]) / 1000, float(offsets["to"]) / 1000
            if not all(math.isfinite(t) for t in (start, end)) or start < 0 or end < start:
                raise ValueError("Whisper returned invalid offsets")
            start = max(start, last)
            end = min(duration, end, audio.getnframes() / rate)
            words = " ".join(item["text"].split())
            if end - start < .05 or not words or re.fullmatch(r"\[.*?\]|\(.*?\)", words):
                continue
            if phrase and (start - last > .8 or end - phrase[0]["start"] > 15):
                cues.extend(align_phrase(phrase, audio))
                phrase = []
            phrase.append({"start": start, "end": end, "text": words})
            last = end
            if re.search(r"[.!?…。！？][\"'’”)]?$", words):
                cues.extend(align_phrase(phrase, audio))
                phrase = []
        cues.extend(align_phrase(phrase, audio))
    return cues


def transcribe(wav, duration, directory, model, language):
    prefix = directory / "asr"
    run([tool("whisper-cli"), "-m", str(model), "-f", str(wav), "-l", language,
         "-ng", "-ml", "43", "-sow", "-oj", "-of", str(prefix), "-t", "6"])
    data = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
    return read_cues(data, wav, duration), data.get("result", {}).get("language", language)

