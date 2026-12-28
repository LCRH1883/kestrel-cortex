"""Case-scoped message search. Private imports never enter the evidence index. Messages out of the case scope
(services/case_scope) are left out."""

from collections import Counter, defaultdict
from datetime import timedelta

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from .models import ChatMessage, ChatParticipant, ChatReview, ChatReviewPerson
from .services import case_scope as scope_svc
from .services import people, visible
from .services.private_timeline import local_time

PAGE_SIZE = 50


class Filters(serializers.Serializer):
    chats = serializers.ListField(child=serializers.RegexField(r"^[rf][1-9]\d*$"), default=list)
    people = serializers.ListField(child=serializers.RegexField(r"^(?:[ps]\d+|r\d+-\d+)$"), default=list)
    q = serializers.CharField(max_length=300, allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, default=1)


class Results:
    def __init__(self, case, filters):
        self.names = {p["id"]: p["name"] for p in people.party_choices(case)}
        self.chats = []
        self.options = {}
        self.groups = []
        self.chosen = set(filters["chats"])
        self.selected = set(filters["people"])
        self.term = filters["q"]
        self.offset = (filters["page"] - 1) * PAGE_SIZE
        self.total = 0
        self.remaining = PAGE_SIZE
        self.matched = 0

    def identity(self, party, fallback):
        return f"p{party}" if party in self.names else fallback

    def add(self, chat, senders, counts, load):
        self.chats.append(chat)
        included = not self.chosen or chat["key"] in self.chosen
        for sender, (key, name, detail) in senders.items():
            count = counts.get(sender, 0) if included else 0
            if not count and key not in self.selected:
                continue
            linked = key.startswith("p")
            option = self.options.setdefault(key, {
                "value": key, "label": self.names[int(key[1:])] if linked else name,
                "aliases": set(), "count": 0, "chats": set(),
            })
            option["count"] += count
            if count:
                option["chats"].add(chat["key"])
            if name != option["label"]:
                option["aliases"].add(name)
            if not linked:
                option["aliases"].update(filter(None, [chat["title"], detail]))

        if not included:
            return
        ids = {i for i in counts if not self.selected or senders[i][0] in self.selected}
        count = sum(counts[i] for i in ids)
        if not count:
            return
        self.matched += 1
        start = max(0, self.offset - self.total)
        self.total += count
        if start >= count or not self.remaining:
            return
        rows = load(ids, start, self.remaining)
        for row in rows:
            row["person"] = senders[row.pop("id")][0]
            text = row["body"]
            if len(text) > 500:
                pos = text.casefold().find(self.term.casefold())
                start_at = min(max(0, pos - 90), len(text) - 500)
                row["body"] = ("…" if start_at else "") + text[start_at:start_at + 500]
                if start_at + 500 < len(text):
                    row["body"] += "…"
        self.remaining -= len(rows)
        self.groups.append({**chat, "count": count, "rows": rows})

    def payload(self):
        options = [{**o, "aliases": sorted(o["aliases"]), "chats": len(o["chats"])}
                   for o in self.options.values()]
        return {"chats": self.chats, "people": options, "groups": self.groups, "total": self.total,
                "matched": self.matched, "page_size": PAGE_SIZE}


def _private(case, user, result, case_scope=None):
    drafts = ChatReview.objects.filter(owner=user, proceeding=case).defer("original").order_by("id")
    titles = Counter()
    term = result.term.casefold()
    mapping = defaultdict(dict)
    for review, seq, party in ChatReviewPerson.objects.filter(review__in=drafts).values_list(
            "review_id", "sender_seq", "party_id"):
        mapping[review][seq] = party
    for draft in drafts.iterator(chunk_size=1):
        titles[draft.name] += 1
        title = draft.name if titles[draft.name] == 1 else f"{draft.name} ({titles[draft.name]})"
        chat = {"key": f"r{draft.id}", "title": title, "review": draft.id, "revision": draft.revision}
        links = mapping[draft.id]
        senders, rows = {}, []
        for row in people.sender_rows(draft.rows):
            sender = row.get("sender_seq")
            if not sender or str(row["seq"]) in draft.marks:
                continue
            if case_scope and case_scope.fold_at(local_time(row)[0]):
                continue  # out of the case scope
            if sender not in senders:
                key = result.identity(links.get(sender), f"r{draft.id}-{sender}")
                senders[sender] = (key, row["sender"], row.get("phone") or row.get("handle"))
            if not term or term in row["body"].casefold() or term in row["sender"].casefold():
                rows.append(row)

        def load(ids, start, size):
            selected = [r for r in rows if r["sender_seq"] in ids]
            return [{"id": r["sender_seq"], "seq": r["seq"], "sender": r["sender"],
                     "time": r["time"], "body": r["body"],
                     "owner": r.get("direction") == "sent" or (not r.get("direction") and
                               r["sender_seq"] == draft.owner_seq)} for r in selected[start:start + size]]

        result.add(chat, senders, Counter(r["sender_seq"] for r in rows), load)


def _filed(case, result, case_scope=None):
    sources = visible.sources(case)
    flags = scope.flags_for_items(case, [s.version.evidence_item for s in sources])
    sources = [s for s in sources if s.current_run_id and not flags.get(s.version.evidence_item_id)]
    ids = {s.id for s in sources}
    links = people.parties_for(ids, ids, case)
    participants = defaultdict(dict)
    owners = set()
    runs = {s.current_run_id: s.id for s in sources}
    for p in ChatParticipant.objects.filter(run_id__in=runs):
        if p.is_self:
            owners.add(p.id)
        party = links[runs[p.run_id]].get((p.name, p.phone), {}).get("party")
        participants[p.run_id][p.id] = (result.identity(party, f"s{p.id}"), p.name, p.phone or p.handle)
    messages = ChatMessage.objects.filter(run_id__in=runs, participant_id__isnull=False).exclude(kind="system")
    if result.term:
        messages = messages.filter(Q(body_text__icontains=result.term) | Q(sender__icontains=result.term))
    if case_scope:
        out = Q()
        for s in sources:
            out |= Q(run_id=s.current_run_id) & case_scope.out_q(offset=timedelta(seconds=s.clock_offset_seconds))
        messages = messages.exclude(out)
    counts = defaultdict(dict)
    for item in messages.values("run_id", "participant_id").annotate(n=Count("id")):
        counts[item["run_id"]][item["participant_id"]] = item["n"]
    for source in sources:
        item = source.version.evidence_item
        chat = {"key": f"f{source.id}", "title": source.title or item.title or item.label,
                "label": item.label, "v": source.version.number, "gen": source.current_run.generation}

        def load(ids, start, size):
            qs = messages.filter(run_id=source.current_run_id, participant_id__in=ids).order_by("seq")
            return [{"id": m.participant_id, "seq": m.seq, "sender": m.sender, "time": m.sent_raw,
                     "body": m.body_text, "owner": m.participant_id in owners} for m in qs[start:start + size]]

        result.add(chat, participants[source.current_run_id], counts[source.current_run_id], load)


@api_view(["POST"])
def across(request, code):
    case = get_object_or_404(Proceeding, code=code)
    form = Filters(data=request.data)
    form.is_valid(raise_exception=True)
    result = Results(case, form.validated_data)
    narrowed = scope_svc.for_case(case)
    _private(case, request.user, result, narrowed)
    _filed(case, result, narrowed)
    return Response(result.payload(), headers={"Cache-Control": "private, no-store"})
