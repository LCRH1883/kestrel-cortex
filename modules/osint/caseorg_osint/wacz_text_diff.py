"""A bounded, whitespace-normalized comparison of the two archive readings."""

from difflib import SequenceMatcher

MAX_WORD_GROUPS = 1024
MAX_CHANGES = 64
MAX_EXCERPT = 640


def _common_ends(left, right):
    start, stop = 0, min(len(left), len(right))
    while start < stop and left[start] == right[start]:
        start += 1
    end = 0
    while end < stop - start and left[-1 - end] == right[-1 - end]:
        end += 1
    return start, end


def _excerpt(text):
    if len(text) <= MAX_EXCERPT:
        return text
    return text[:MAX_EXCERPT // 2].rstrip() + " … " + text[-MAX_EXCERPT // 2:].lstrip()


def _row(left, right, i, j, k, n):
    # Leave a little context on replacements; keep a genuinely absent side empty.
    before, after = " ".join(left[i:j]), " ".join(right[k:n])
    if before and after:
        start = end = 0
        if max(len(before), len(after)) > MAX_EXCERPT:
            start, end = _common_ends(before, after)
            start, end = max(0, start - 20), max(0, end - 20)
            before = before[start:len(before) - end]
            after = after[start:len(after) - end]
        prefix = " ".join(left[max(0, i - 3):i])
        suffix = " ".join(left[j:j + 3])
        # Context must be common to both readings, never attribute one side's words to the other.
        if not start and prefix and left[max(0, i - 3):i] == right[max(0, k - 3):k]:
            before, after = prefix + " " + before, prefix + " " + after
        if not end and suffix and left[j:j + 3] == right[n:n + 3]:
            before, after = before + " " + suffix, after + " " + suffix
        if start:
            before, after = "…" + before, "…" + after
        if end:
            before, after = before + "…", after + "…"
    clipped = max(len(before), len(after)) > MAX_EXCERPT
    return {"before": _excerpt(before), "after": _excerpt(after)}, clipped


def text_changes(before, after, before_partial, after_partial, *, positions=False):
    partial = before_partial or after_partial
    if before is None or after is None:
        return {"status": "unavailable", "partial": True, "changes": [], "omitted": 0}
    left, right = before.split(), after.split()
    start, end = _common_ends(left, right)
    lstop, rstop = len(left) - end, len(right) - end
    if start == lstop == rstop:
        return {"status": "unchanged", "partial": partial, "changes": [], "omitted": 0}

    # Match the entire available reading, even when an edit is deep in a long paragraph.
    # Group very long unmatched ranges to bound the quadratic work of SequenceMatcher.
    longest = max(lstop - start, rstop - start)
    width = max(1, (longest + MAX_WORD_GROUPS - 1) // MAX_WORD_GROUPS)

    def groups(words, stop):
        return [tuple(words[i:min(i + width, stop)]) for i in range(start, stop, width)]

    matcher = SequenceMatcher(None, groups(left, lstop), groups(right, rstop))
    changes, omitted = [], 0
    uncertain_tail = False
    for kind, i, j, k, n in matcher.get_opcodes():
        if kind == "equal":
            continue
        i, j = start + i * width, min(lstop, start + j * width)
        k, n = start + k * width, min(rstop, start + n * width)
        # Stop at an incomplete reading's boundary. Text beyond it may still exist in the original.
        if (before_partial and j == len(left)) or (after_partial and n == len(right)):
            uncertain_tail = True
            continue
        if len(changes) >= MAX_CHANGES:
            omitted += 1
            continue
        row, clipped = _row(left, right, i, j, k, n)
        if positions:
            row["spans"] = ((i, j), (k, n))
        partial |= clipped
        changes.append(row)
    status = "changed" if changes else "unavailable" if uncertain_tail else "unchanged"
    return {"status": status, "partial": partial or bool(omitted), "changes": changes, "omitted": omitted}
