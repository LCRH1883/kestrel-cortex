"""Which chats are the same conversation (plan §5.6 "Sorting a batch"), worked out locally: no AI, nothing sent.

Two chats are paired when they share messages:
- ``identical``: the same chat file (the original's sha256, or the chat file inside a zip, so a zip and its
  unzipped copy are found too);
- ``teams_parts``: a Teams message id in both (``ChatMessage.external_id``), or the same conversation / ThreadId
  recorded by the Purview import (``ChatSource.stats["purview"]["thread_id"]``);
- ``overlap``: text exports with enough of the same messages, compared by minute as written on the device, sender
  and normalised body. Exports written on devices in different timezones, or naming a sender differently, are
  not found this way.

Pairs are joined into groups. A group is only a suggestion to label chats: nothing is merged, no chat or parse
row changes. Callers pass the chats a proceeding can see (``visible.sources``); nothing else is read.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections import Counter, defaultdict
from itertools import combinations

from ..models import ChatMessage, ChatParseSettings, ChatSource
from . import purview

MIN_SHARED = 3      # same messages needed before two text exports are called overlapping
MIN_SHARE = 0.2     # ... and their share of the smaller chat's comparable messages
MAX_FAN = 40        # a message key in more chats than this is boilerplate, not a sign of one conversation
SAMPLE_IDS = 3
BASES = ("identical", "teams_parts", "overlap")


def chat_row(s: ChatSource) -> dict:
    """What a group shows about one chat (the same facts the AI kind sends, minus the people)."""
    version = s.version
    return {"source": s.id, "label": version.evidence_item.label, "title": s.title, "platform": s.platform,
            "platform_label": s.get_platform_display(), "message_count": s.message_count,
            "first": s.coverage_start.isoformat() if s.coverage_start else None,
            "last": s.coverage_end.isoformat() if s.coverage_end else None, "file": version.original_name}


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _key(*parts: str) -> bytes:
    return hashlib.blake2b("\0".join(parts).encode(), digest_size=10).digest()


def file_hashes(sources: list[ChatSource]) -> dict[int, str]:
    """{source id: sha256 of the chat file}: the member read from a zip, else the original itself."""
    inside = dict(ChatParseSettings.objects.filter(run_id__in=[s.current_run_id for s in sources if s.current_run_id])
                  .exclude(member_sha256="").values_list("source_id", "member_sha256"))
    whole = dict(ChatSource.objects.filter(id__in=[s.id for s in sources]).values_list("id", "version__blob__sha256"))
    return {s.id: inside.get(s.id) or whole.get(s.id, "") for s in sources}


def _pair(found: dict, a: int, b: int) -> dict:
    key = (a, b) if a < b else (b, a)
    if key not in found:
        found[key] = {"identical": False, "thread_id": "", "shared_ids": 0, "ids": [], "shared_text": 0,
                      "first": "", "last": ""}
    return found[key]


def _shared_messages(sources: list[ChatSource], found: dict) -> dict[int, int]:
    """Count the messages each pair of chats has in common; returns {source id: comparable text messages}."""
    by_run = {s.current_run_id: s.id for s in sources if s.current_run_id}
    threads = {s.id: (s.stats or {}).get("purview", {}).get("thread_id") for s in sources}
    seen: dict[bytes, list] = {}   # key -> [is an id, sample id, local time, source id, ...]
    texts: Counter = Counter()
    rows = (ChatMessage.objects.filter(run_id__in=list(by_run)).order_by()
            .values_list("run_id", "external_id", "sent_local", "sender", "body_text", "participant__handle", "sent_at").iterator(chunk_size=5000))
    for run_id, external_id, sent_local, sender, body, handle, sent_at in rows:
        sid = by_run[run_id]
        if external_id:
            key, entry = _key("i", external_id, handle or sender, str(sent_at), body), [True, external_id, sent_local]
        else:
            body = _norm(body)
            if not (sent_local and sender and body):
                continue  # system lines and bare attachments say too little to compare
            key, entry = _key("t", sent_local[:16], _norm(sender), body), [False, "", sent_local]
        at = seen.setdefault(key, entry)
        if sid not in at[3:]:
            at.append(sid)
            texts[sid] += not at[0]
    for is_id, sample, when, *ids in seen.values():
        if not 2 <= len(ids) <= MAX_FAN:
            continue
        for a, b in combinations(ids, 2):
            if is_id and threads[a] and threads[b] and threads[a] != threads[b]:
                continue
            p = _pair(found, a, b)
            if is_id:
                p["shared_ids"] += 1
                if len(p["ids"]) < SAMPLE_IDS:
                    p["ids"].append(sample)
            else:
                p["shared_text"] += 1
            if when:
                p["first"] = min(p["first"] or when, when)
                p["last"] = max(p["last"], when)
    return texts


def compare(sources: list[ChatSource]) -> dict[tuple[int, int], dict]:
    """{(source id, source id): evidence} for every pair with anything in common. ``basis`` is the strongest
    ground that holds, or "" when what they share is below the threshold (shown next to an AI suggestion)."""
    found: dict[tuple[int, int], dict] = {}
    same_file, same_thread = defaultdict(list), defaultdict(list)
    for sid, sha in file_hashes(sources).items():
        if sha:
            same_file[sha].append(sid)
    for s in sources:
        thread = ((s.stats or {}).get(purview.STATS_KEY) or {}).get("thread_id") or ""
        if thread:
            same_thread[thread].append(s.id)
    for ids in same_file.values():
        for a, b in combinations(ids, 2):
            _pair(found, a, b)["identical"] = True
    for thread, ids in same_thread.items():
        for a, b in combinations(ids, 2):
            _pair(found, a, b)["thread_id"] = thread
    texts = _shared_messages(sources, found)
    for (a, b), p in found.items():
        p["of"] = min(texts[a], texts[b])
        if p["identical"]:
            p["basis"] = "identical"
        elif p["shared_ids"] or p["thread_id"]:
            p["basis"] = "teams_parts"
        elif p["shared_text"] >= MIN_SHARED and p["shared_text"] >= MIN_SHARE * p["of"]:
            p["basis"] = "overlap"
        else:
            p["basis"] = ""
    return found


def pair_out(labels: dict[int, str], a: int, b: int, p: dict) -> dict:
    return {"a": labels[a], "b": labels[b], **p}


def candidates(sources: list[ChatSource], apart: list[set[int]] = ()) -> list[dict]:
    """Groups of chats that share messages, largest first. ``apart`` are sets of source ids someone has said are
    not the same conversation: a pair inside one of them is not offered again."""
    by_id = {s.id: s for s in sources}
    labels = {s.id: s.version.evidence_item.label for s in sources}
    pairs = {k: p for k, p in compare(sources).items()
             if p["basis"] and not any(k[0] in group and k[1] in group for group in apart)}
    parent = {sid: sid for sid in by_id}

    def root(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in pairs:
        parent[root(a)] = root(b)
    members: dict[int, list[int]] = defaultdict(list)
    for sid in by_id:
        members[root(sid)].append(sid)
    out = []
    for ids in members.values():
        if len(ids) < 2:
            continue
        ids.sort(key=lambda i: labels[i])
        inside = [pair_out(labels, a, b, p) for (a, b), p in sorted(pairs.items()) if a in ids]
        bases = {p["basis"] for p in inside}
        titles = Counter(by_id[i].title for i in ids if by_id[i].title)
        out.append({
            "key": "+".join(labels[i] for i in ids), "basis": bases.pop() if len(bases) == 1 else "mixed",
            "chats": [chat_row(by_id[i]) for i in ids], "pairs": inside,
            "suggested_label": titles.most_common(1)[0][0] if titles else labels[ids[0]],
        })
    out.sort(key=lambda g: (-len(g["chats"]), g["key"]))
    return out
