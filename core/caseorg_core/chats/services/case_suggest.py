"""Which case does an unfiled chat belong to? (plan §5.6 "Sorting a batch", proposal kind ``case_assignment``.)

A chat imported without a case sits in the Evidence Inbox: its acquisition has no approved grant, so no proceeding
can see it and the policy layer refuses every AI destination for it. The suggestions here are therefore built on
this machine from plain comparisons, with no AI and nothing sent anywhere:

- a sender with the same phone number (last ten digits) or the same account as a sender of a chat already in the
  proceeding: strong;
- a sender with the same name as such a sender: weak, and said so (the phone owner and labels such as "Me" are
  never compared by name);
- a sender with the same whole name as a party of the proceeding: weak;
- the export's title or file name containing a party's name: weak.

The Inbox chat is read as the signed-in reviewer's private review (``policy.REVIEW``); the chats of each proceeding
come from ``visible.sources`` (documents.scope), so a chat a proceeding cannot see never becomes a reason.
Nothing here files anything: filing is ``review.services.assign``, called by the API after the user confirms.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db.models import Exists, OuterRef, QuerySet

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.cases.roles import counted
from caseorg_core.documents.models import Acquisition, DocumentVersion, UseGrant
from caseorg_core.review import policy

from ..models import ChatMessage, ChatSource
from . import matches, visible

STRONG, WEAK = "strong", "weak"
POINTS = {"phone": 10, "account": 10, "name": 2, "party_sender": 2, "party_title": 1}
MAX_REASONS = 12
MAX_LANGUAGE_MESSAGES = 50_000
SENDER_CHUNK = 10  # chats per matches.senders call, so its row cap never drops a whole chat
SCRIPTS = {"hangul": "Korean (Hangul letters)", "latin": "Latin letters (English, French and others)",
           "other": "Other scripts"}


# ------------------------------------------------------------------ what is in the Inbox, and where it may go


def _unfiled() -> QuerySet[Acquisition]:
    approved = UseGrant.objects.filter(acquisition=OuterRef("pk"), status=UseGrant.Status.APPROVED)
    return Acquisition.objects.filter(~Exists(approved))


def inbox_chats(user, acquisition_id: int | None = None) -> list[tuple[Acquisition, ChatSource]]:
    """Chat copies with no approved grant anywhere, newest first, each with the chat read from those bytes."""
    chat = DocumentVersion.objects.filter(
        kind=DocumentVersion.Kind.CHAT, evidence_item=OuterRef("evidence_item"), blob=OuterRef("blob"),
        chat_source__isnull=False,
    )
    qs = _unfiled().filter(Exists(chat)).select_related("evidence_item", "blob").order_by("-created_at", "-id")
    if acquisition_id is not None:
        qs = qs.filter(pk=acquisition_id)
    out = []
    for acq in qs[:500]:
        if not policy.decide(user, None, acquisition=acq, destination=policy.REVIEW):
            continue
        source = (ChatSource.objects.filter(version__evidence_item=acq.evidence_item, version__blob=acq.blob)
                  .select_related("version__evidence_item", "current_run").order_by("-version__number").first())
        if source is not None:
            out.append((acq, source))
    return out


def fileable_proceedings() -> list[Proceeding]:
    """Proceedings the user can file into: the same rule as the Inbox's own assign (review/api.py ``_do_assign``),
    which accepts every proceeding that exists. One place to narrow when proceedings get their own access rule."""
    return list(Proceeding.objects.order_by("code"))


# ------------------------------------------------------------------ scoring


@dataclass
class _Case:
    proceeding: Proceeding
    people: list[dict]
    parties: list[tuple[str, str]]  # (name, role label)


@dataclass
class Context:
    """The proceedings, their chats' senders and their parties, read once for a whole Inbox listing."""

    cases: list[_Case] = field(default_factory=list)

    @classmethod
    def load(cls) -> "Context":
        cases = []
        for proceeding in fileable_proceedings():
            sources = visible.sources(proceeding)
            people: list[dict] = []
            for i in range(0, len(sources), SENDER_CHUNK):
                people += matches.senders(sources[i:i + SENDER_CHUNK])
            parties = {}
            for pp in counted(proceeding.parties.exclude(status=ProceedingParty.Status.REMOVED)).select_related("party"):
                parties.setdefault(_norm(pp.party.name), (pp.party.name.strip(), pp.get_role_display()))
            cases.append(_Case(proceeding, people, [v for k, v in parties.items() if len(k) >= 3]))
        return cls(cases)


def _norm(text: str) -> str:
    return " ".join((text or "").split()).casefold()


def _nameable(row: dict) -> bool:
    """A real name of someone else: not the phone owner, not a label such as "Me"."""
    name = row["name"].strip()
    return bool(name) and not row["is_self"] and name.casefold() not in matches.SELF_WORDS


def _who(row: dict) -> str:
    return row["name"].strip() or row["phone"] or row["handle"] or "A sender"


def _chats(labels: list[str]) -> str:
    labels = sorted(set(labels))
    more = f" and {len(labels) - 3} more" if len(labels) > 3 else ""
    return ", ".join(labels[:3]) + more


def _sender_reasons(source: ChatSource, mine: list[dict], case: _Case) -> list[dict]:
    people = mine + [r for r in case.people if r["source"] != source.id]
    grouped: dict[tuple[str, str, str], dict] = {}
    for m in matches.local(source, people):
        a, b = m["this"], m["other"]
        g = grouped.setdefault((m["basis"], a["name"], a["phone"]), {"this": a, "labels": []})
        g["labels"].append(b["label"])
    strong = {(k[1], k[2]) for k in grouped if k[0] != "name"}
    out = []
    for (basis, name, phone), g in grouped.items():
        a, where = g["this"], _chats(g["labels"])
        if basis == "phone":
            text = f"{_who(a)} has the same phone number ({a['phone']}) as a sender in {where}."
        elif basis == "account":
            text = f"{_who(a)} has the same account ({a['handle']}) as a sender in {where}."
        elif (name, phone) in strong:
            continue  # already tied to this case by number or account
        else:
            text = (f"A sender in {where} is also called {a['name'].strip()}. "
                    "Same name only: it can be a different person.")
        out.append({"basis": basis, "strength": WEAK if basis == "name" else STRONG, "text": text,
                    "evidence": sorted(set(g["labels"]))[:10]})
    return out


def _party_reasons(source: ChatSource, acq: Acquisition, mine: list[dict], case: _Case) -> list[dict]:
    names = {_norm(r["name"]): r["name"].strip() for r in mine if _nameable(r)}
    titles = [("title", (source.stats or {}).get("meta", {}).get("title") or ""),
              ("title", source.title), ("file name", acq.original_filename)]
    out = []
    for party, role in case.parties:
        key = _norm(party)
        if key in names:
            out.append({"basis": "party_sender", "strength": WEAK, "evidence": [party],
                        "text": f"The sender {names[key]} has the same name as the party {party} ({role}). "
                                "Same name only: it can be a different person."})
        pattern = re.compile(rf"(?<!\w){re.escape(key)}(?!\w)")
        for what, text in titles:
            if text and pattern.search(_norm(text)):
                out.append({"basis": "party_title", "strength": WEAK, "evidence": [party],
                            "text": f"The {what} “{text.strip()[:120]}” contains the name of the party "
                                    f"{party} ({role})."})
                break
    return out


def suggestions(source: ChatSource, acq: Acquisition, context: Context) -> list[dict]:
    """Proceedings this chat may belong to, best first; empty when nothing matches."""
    mine = matches.senders([source])
    out = []
    for case in context.cases:
        reasons = _sender_reasons(source, mine, case) + _party_reasons(source, acq, mine, case)
        if not reasons:
            continue
        reasons.sort(key=lambda r: -POINTS[r["basis"]])
        p = case.proceeding
        out.append({
            "proceeding": p.code, "proceeding_label": p.display_label, "proceeding_status": p.status,
            "score": sum(POINTS[r["basis"]] for r in reasons),
            "strength": STRONG if any(r["strength"] == STRONG for r in reasons) else WEAK,
            "reasons": reasons[:MAX_REASONS],
        })
    out.sort(key=lambda s: (-s["score"], s["proceeding"]))
    return out


# ------------------------------------------------------------------ title, languages, who produced it


def suggested_title(source: ChatSource, acq: Acquisition) -> dict:
    """The export's own title; else "<app> chat with <the other senders>"; else what it is called now.
    A current title that already carries the export's title (the reading names a chat "<format> · <title>") is
    kept, so the suggestion never says less than the chat list does."""
    own = ((source.stats or {}).get("meta", {}).get("title") or "").strip()
    if own:
        title = source.title if own.casefold() in source.title.casefold() else own
        return {"title": title[:300], "basis": "export", "basis_label": "The title written in the export"}
    others = [r["name"].strip() for r in matches.senders([source]) if _nameable(r)]
    if others:
        names = ", ".join(others[:3]) + (f" and {len(others) - 3} more" if len(others) > 3 else "")
        return {"title": f"{source.get_platform_display()} chat with {names}"[:300], "basis": "senders",
                "basis_label": "Made from the app and the other senders"}
    return {"title": source.title or acq.original_filename, "basis": "current",
            "basis_label": "Its current title (the export names nobody else)"}


def _script(ch: str) -> str | None:
    if not ch.isalpha():
        return None
    o = ord(ch)
    if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
        return "hangul"
    if o < 0x250 or 0x1E00 <= o <= 0x1EFF:
        return "latin"
    return "other"


def script_shares(texts) -> list[dict]:
    """Share of the letters in each script, largest first. Plain counts: a script, not a detected language."""
    counts = {"hangul": 0, "latin": 0, "other": 0}
    for text in texts:
        for ch in text:
            script = _script(ch)
            if script:
                counts[script] += 1
    total = sum(counts.values())
    rows = [{"script": k, "label": SCRIPTS[k], "letters": n, "share": round(n / total, 3)}
            for k, n in counts.items() if n]
    return sorted(rows, key=lambda r: -r["letters"])


def languages(source: ChatSource) -> list[dict]:
    if not source.current_run_id:
        return []
    skip = (ChatMessage.Kind.SYSTEM, ChatMessage.Kind.DELETED, ChatMessage.Kind.MEDIA_MISSING)
    texts = (ChatMessage.objects.filter(run_id=source.current_run_id).exclude(kind__in=skip).order_by("seq")
             .values_list("body_text", flat=True)[:MAX_LANGUAGE_MESSAGES])
    return script_shares(texts.iterator())


def produced_by(source: ChatSource) -> dict:
    """The owner's own export when the reading has a phone or account owner; otherwise unknown, never guessed."""
    owner = next((r["name"].strip() for r in matches.senders([source]) if r["is_self"]), "") or source.self_name
    if owner:
        return {"value": "owner", "label": "The owner's own export",
                "detail": f"The export is read with {owner} as the owner of the phone or account."}
    return {"value": "unknown", "label": "Not known",
            "detail": "The export does not say whose phone or account it came from, so nothing is assumed."}


def row(acq: Acquisition, source: ChatSource, context: Context) -> dict:
    return {
        "acquisition_id": acq.id, "label": acq.evidence_item.label, "title": source.title,
        "original_filename": acq.original_filename, "received_from": acq.received_from,
        "platform": source.platform, "platform_label": source.get_platform_display(),
        "status": source.status, "status_label": source.get_status_display(),
        "message_count": source.message_count,
        "suggested_title": suggested_title(source, acq),
        "languages": languages(source),
        "produced_by": produced_by(source),
        "suggestions": suggestions(source, acq, context),
    }
