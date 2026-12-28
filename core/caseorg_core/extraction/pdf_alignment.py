"""Conservative alignment when a secondary transcript reflows handwritten lines."""

from collections import defaultdict
from difflib import SequenceMatcher


def _key(word):
    return word.strip(".,;:!?-").casefold()


def _aligned(old, words, positions):
    # Only consider offsets supported by two distinct matching words on this line.
    anchors = defaultdict(set)
    for i, word in enumerate(old):
        key = _key(word)
        if len(key) < 3:
            continue
        for pos in positions.get(key, ()):
            start = pos - i
            if 0 <= start <= len(words) - len(old):
                anchors[start].add(key)
    choices = []
    for start, keys in anchors.items():
        if len(keys) < 2:
            continue
        new = words[start:start + len(old)]
        ratio = SequenceMatcher(None, " ".join(old).casefold(), " ".join(new).casefold()).ratio()
        if ratio >= .80:
            choices.append((ratio, start, new))
    choices.sort(reverse=True)
    if not choices or len(choices) > 1 and choices[0][0] - choices[1][0] < .06:
        return None
    return choices[0][2]


def _split(old, new, following):
    """Keep the tail of a wrapped word with its original polygon."""
    if not following:
        return
    tail = _key(following.split()[0])
    whole = _key(new[-1])
    if len(tail) >= 3 and whole.endswith(tail) and len(whole) >= len(tail) + 2:
        prefix = whole[:-len(tail)]
        if _key(old[-1]).startswith(prefix):
            new[-1] = new[-1][:len(prefix)] + "-"


def reflow(lines, transcript, compatible):
    words = transcript.split()
    if len(words) > 1200:
        return
    positions = defaultdict(list)
    for i, word in enumerate(words):
        positions[_key(word)].append(i)
    for index, line in enumerate(lines):
        if "original" in line or "alternative" in line:
            continue
        old = line["text"].split()
        if not 4 <= len(old) <= 24 or len(line["text"]) > 400:
            continue
        new = _aligned(old, words, positions)
        if new and not compatible(old, new):
            new = None
        if new:
            if index and lines[index-1]["text"].endswith("-") and _key(new[0]).endswith(_key(old[0])):
                new[0] = old[0]
            _split(old, new, lines[index+1]["text"] if index+1 < len(lines) else "")
        else:
            # A damaged line may still have a unique pair immediately before
            # one misread word. Keep every other token from the primary OCR.
            if line.get("recovered"):
                continue
            new = old.copy()
            for i in range(2, len(old)):
                a, b, c = map(_key, old[i-2:i+1])
                if len(a) + len(b) < 10 or len(c) < 6:
                    continue
                hits = [j for j in positions[b] if 0 < j < len(words)-1 and _key(words[j-1]) == a]
                if len(hits) == 1:
                    candidate = words[hits[0]+1]
                    if SequenceMatcher(None, c, _key(candidate)).ratio() >= .66:
                        new[i] = candidate
        text = " ".join(new)
        if text.casefold() == line["text"].casefold() or not text.isprintable() or len(text) > 500:
            continue
        if not compatible(old, new):
            continue
        line.update(original=line["text"], text=text, disagreement=True)
