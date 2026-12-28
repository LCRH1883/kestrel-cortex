"""Optional second reading of handwritten notes and letters in a private OCR preview."""

import http.client
import json
import re
from difflib import SequenceMatcher

from caseorg_core.citations import quote_words

from . import pdf_alignment

MODEL = "qwen3.5:4b"
DIGEST = "7f3251fa6878a78a606bcb3c074283306e5ad2ea411a7774a9dd98a4bc7f2d13"


def _request(port, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=45)
    try:
        conn.request("POST" if body else "GET", path, json.dumps(body) if body else None,
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read(262145)
        if response.status != 200 or len(raw) > 262144:
            return {}
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    finally:
        conn.close()


def _compatible(old, new):
    if old.casefold() == new.casefold() or not any(c.isnumeric() for c in old + new):
        return True
    if old in ("I", "l") and new.isdecimal() and len(new) == 1:
        return True
    return (len(old) == len(new) and len(old) >= 3 and old[0] == "1" and old[1:].isalpha()
            and new[0].lower() in ("i", "l", "f") and new[1:].lower() == old[1:].lower())


def _negatives(words):
    # A negation moved to a different clause can reverse the reading.
    tokens = quote_words.read(" ".join(words)).words
    return [(i, word) for i, word in enumerate(tokens) if quote_words.is_negation(word)]


# A second reading can alter an amount or date without changing a single digit.
_QUALIFIER = re.compile(
    r"(?:[+−–—%‰().,/:$€£₩¥-]+|usd|cad|krw|eur|gbp|jpy|cny|aud|hkd|원|달러|년|월|일|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?", re.I,
)


# Keep this list aligned with the number warnings in readingNumbers.ts.
_UNIT = re.compile(
    r"[ap]\.?m|seconds?|minutes?|hours?|days?|weeks?|months?|years?|percent|"
    r"thousand|million|billion|trillion|dollars?|cents?|euros?|pounds?|yen|won|오전|오후|"
    r"(?:천|만|억|조)(?:원|달러)?(?:입니다|을|이|은)?|"
    r"(?:원|달러|퍼센트|시|분|초|시간|일|주|개월|년|월)(?:입니다|까지|이내|부터|에|간|을|이|은)?",
    re.I,
)


def _unit(word):
    return _UNIT.fullmatch(word.rstrip(".,:;!?)]"))


def _unit_change(old, new):
    # Even a low-similarity pair like "2 days" and "2 months" can be
    # compared for review if only the unit changed beside the same number.
    if len(old) != len(new):
        return False
    changes = [i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a.casefold() != b.casefold()]
    if len(changes) != 1:
        return False
    i = changes[0]
    return bool(_unit(old[i]) and _unit(new[i]) and any(
        0 <= j < len(old) and any(c.isnumeric() for c in old[j]) for j in (i - 1, i + 1)
    ))


def _quantities(words):
    return [w.casefold() for w in words if any(c.isnumeric() for c in w) or _QUALIFIER.fullmatch(w) or _unit(w)]


def _safe(old, new):
    if len(old) != len(new) or _negatives(old) != _negatives(new):
        return False
    numbered = any(c.isnumeric() for word in old + new for c in word)
    for a, b in zip(old, new, strict=True):
        if numbered and a.casefold() != b.casefold() and (_unit(a) or _unit(b)):
            return False
        if not _compatible(a, b):
            return False
        if a.casefold() != b.casefold() and (_QUALIFIER.fullmatch(a) or _QUALIFIER.fullmatch(b)):
            return False
    return True


def compare(value, text):
    """Prefer complete lines and fall back to uniquely anchored word sequences."""
    lines = value["lines"]
    proposed = [part.strip() for part in text.splitlines() if part.strip()]
    if not 0 < len(lines) <= 40 or not 0 < len(proposed) <= 64:
        return
    cursor = 0
    for line in lines:
        old = line["text"]
        primary = old.split()
        if not 2 <= len(primary) <= 80 or len(old) > 500:
            continue
        # Match whole lines in order, even when a margin or signature was missed.
        choices = []
        for pos in range(cursor, min(len(proposed), cursor + 6)):
            new = proposed[pos]
            if len(new) > 500 or not new.isprintable():
                continue
            secondary = new.split()
            if len(primary) != len(secondary) or len(primary) < 4:
                # A missing word can itself be the disagreement. Short or
                # different-length lines may warn, but never replace primary text.
                if abs(len(primary) - len(secondary)) > 1:
                    continue
                if _negatives(primary) == _negatives(secondary) and _quantities(primary) == _quantities(secondary):
                    continue
            score = SequenceMatcher(None, old.casefold(), new.casefold()).ratio()
            if score >= .75 or _unit_change(primary, secondary):
                choices.append((score, pos, new))
        if not choices:
            continue
        choices.sort(reverse=True)
        score, pos, new = choices[0]
        if len(choices) > 1 and score - choices[1][0] < .06:
            continue
        cursor = pos + 1
        if old == new:
            continue
        line["disagreement"] = True
        # Conflicting amounts or polarity require an explicit reviewer correction.
        # Ignore a stray digit inside an OCR word only when the second reading
        # gives the identical word with a single confusable letter in its place.
        if len(primary) < 4 or not _safe(primary, new.split()):
            line["alternative"] = new
            continue
        # Retain the primary spelling of already-agreed lowercase function words.
        new = " ".join(a if a in {"to", "by", "for", "the", "of", "and", "at", "in"}
                       and a == b.lower() else b for a, b in zip(old.split(), new.split(), strict=True))
        if old.casefold() == new.casefold() and sum(w.istitle() for w in old.split()[1:]) <= sum(
            w.istitle() for w in new.split()[1:]
        ):
            continue
        line["text"] = new
        line["original"] = old
    if len(lines) >= 4:
        pdf_alignment.reflow(lines, text, _safe)


def refine(value, image, port):
    if not image or not isinstance(image, str) or len(image) > 800000:
        return
    try:
        models = _request(port, "/api/tags").get("models")
        if not isinstance(models, list) or not any(
            isinstance(m, dict) and m.get("name") == MODEL and m.get("digest") == DIGEST
            and not m.get("remote_model") and not m.get("remote_host") for m in models
        ):
            return
        full_page = value.get("fullPage") is True
        prompt = (
            "Transcribe the entire handwritten historical letter faithfully, including heading, date and signature. "
            "Keep the original line breaks and spelling. Output only the transcription. Use [?] for illegible words."
            if full_page else
            "Read the handwritten English text in this image. Preserve line breaks. Pay special "
            "attention to currency codes, dates and spelling. Use standard sentence "
            "capitalization. Return only the transcription, no formatting."
        )
        payload = {
            "model": MODEL, "stream": False, "think": False,
            "messages": [{"role": "user", "images": [image], "content": prompt}],
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 1000},
        }
        result = _request(port, "/api/chat", payload)
        # Long cursive pages can hit the cap by repeating a single line. Never
        # splice partial replies. Allow one fresh bounded transcription.
        if full_page and result.get("model") == MODEL and result.get("done_reason") == "length":
            payload["options"]["repeat_penalty"] = 1.16
            result = _request(port, "/api/chat", payload)
        message = result.get("message")
        if (result.get("model") == MODEL and result.get("done_reason") == "stop"
                and isinstance(message, dict) and not message.get("tool_calls")
                and isinstance(message.get("content"), str)):
            if full_page:
                draft = message["content"].strip()
                if not draft or len(draft) > 12000 or not draft.replace("\n", "").isprintable():
                    return
                value["cursive"] = draft
            else:
                compare(value, message["content"])
            value["note_model"] = DIGEST
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return
