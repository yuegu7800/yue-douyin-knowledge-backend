"""Compare time-adjacent subtitle and speech evidence without rewriting either."""

from __future__ import annotations

from difflib import SequenceMatcher
import re

from script.transcriber import to_simplified_chinese


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", to_simplified_chinese(text).casefold())


def _closest(caption: str, speech: str) -> tuple[float, str]:
    """Find a local span even when Whisper joins several adjacent subtitles."""
    if not speech:
        return 0.0, ""
    if caption in speech:
        return 1.0, caption
    matcher = SequenceMatcher(None, caption, speech, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size >= 2]
    if not blocks:
        return 0.0, ""
    first, last = blocks[0], blocks[-1]
    left = max(0, first.b - first.a)
    right = last.b + len(caption) - last.a
    candidate = speech[left:right]
    quality = SequenceMatcher(None, caption, candidate, autojunk=False).ratio()
    return quality, candidate


def crosscheck(captions: list[dict], speech: list[dict]) -> dict:
    """Flag similar phrases only. Unrelated on-screen titles are not corrections."""
    compared = 0
    differences = []
    voice = [
        (float(s["start"]), float(s["end"]), _plain(s["text"]))
        for s in speech if s.get("text")
    ]
    cursor = 0
    for i, segment in enumerate(captions):
        original = segment["text"]
        caption = _plain(original)
        if not 4 <= len(caption) <= 180:
            continue
        start = float(segment["start"])
        following = float(captions[i + 1]["start"]) if i + 1 < len(captions) else start + 5
        until = min(start + 8, max(start + 1, following)) + 0.65
        while cursor < len(voice) and voice[cursor][1] < start - 1.25:
            cursor += 1
        window = []
        for index in range(cursor, len(voice)):
            if voice[index][0] > until:
                break
            window.append(voice[index][2])
        quality, phrase = _closest(caption, "".join(window))
        if quality < 0.62:
            continue
        compared += 1
        if quality < 1:
            differences.append({
                "start": start,
                "caption": original,
                "spoken": phrase,
            })

    status = "compared"
    if not captions:
        status = "no_captions"
    elif not speech:
        status = "no_speech"
    elif not compared:
        status = "not_aligned"
    return {
        "status": status,
        "compared": compared,
        "captions": len(captions),
        "differences": differences,
    }
