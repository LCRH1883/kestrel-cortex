"""Reading notes with their links, in batches, and carrying over the old single notes box."""

import hashlib
import re
from collections import defaultdict

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Left

from caseorg_core.cases.merge_models import merges, resolve
from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts import policy, services
from caseorg_core.drafts.models import DocumentSourceLink, NoteBlockLink, WorkingDocument
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.search.service import markdown_plain
from caseorg_core.sync.identity import pks_for_uuids, uuids_for

from ..arguments.api_records import manual_links
from ..arguments.records import KINDS, Catalog
from ..arguments.relationships import related
from ..register.correspondence_models import CorrespondenceEntry

UNTITLED = "Untitled note"
# Records a note can be linked to. The case itself needs no link; private imports stay on one computer.
LINKABLE = {kind: spec.group for kind, spec in KINDS.items() if kind not in ("case", "review")}
CARRIED = {"carried_from": "case_notes"}
SNIPPET = 220
OPENING = SNIPPET * 12
_INLINE = re.compile(r"</?[a-zA-Z][^>]*>|!?\[([^\]]*)\]\([^)]*\)|\*\*|__|~~|==|`|\\(?=[^\w\s])")
_BLOCK_KINDS = {"claim": "claim", "evidence": "evidence", "correspondence": "mail", "authority": "authority",
                "chronology": "event"}


class NoteCatalog(Catalog):
    """The records a note can be linked to: everything this case may open on screen.

    A shared link hides a record tagged privileged or restricted, because the record at its other end may be used
    in court. A note never is: it is private work product. So a note about a privileged email can be linked to it.
    What is not visible in the case at all (sealed, revoked, never granted) stays out: the queries see to that.
    """

    @property
    def sensitive_letters(self):
        return CorrespondenceEntry.objects.none()

    def _query(self, kind):
        # The notes list shows every note of the case, so the notes about one record do too.
        return WorkingDocument.objects.filter(proceeding=self.case, archived_at=None).select_related(
            "head") if kind == "draft" else super()._query(kind)

    def allowed(self, kind, obj):
        return kind != "draft" or super().allowed(kind, obj)

    def permitted_rows(self, kind, qs):
        if kind == "draft":
            yield from super().permitted_rows(kind, qs)
        else:
            yield from qs.iterator(chunk_size=64)


def notes_of(case):
    return WorkingDocument.objects.filter(
        proceeding=case, kind=WorkingDocument.Kind.NOTE, format=WorkingDocument.Format.MARKDOWN, head__isnull=False,
    ).select_related("proceeding", "head__document", "created_by")


def listing(qs):
    """Only what a list row needs: the opening of each text, not the whole of it."""
    return qs.defer("head__text", "head__search_text").annotate(opening=Left("head__text", OPENING))


def search(qs, words: str):
    """Notes holding every word, in the title or the text."""
    for word in normalize_for_search(words).split():
        qs = qs.filter(Q(title__icontains=word) | Q(head__search_text__contains=word))
    return qs


def plain(text: str) -> str:
    return " ".join(_INLINE.sub(lambda m: m[1] or "", markdown_plain(text)).split())


def snippet(title: str, text: str) -> str:
    """The opening words, without the title when the text repeats it."""
    words = plain(text[:OPENING])
    if words.startswith(title):
        words = words[len(title):].lstrip(" .:–—-")
    return words if len(words) <= SNIPPET else words[:SNIPPET].rsplit(" ", 1)[0] + "…"


def links_of(catalog: Catalog, docs) -> dict[int, list[dict]]:
    """{note pk: [destination]}. ``manual`` marks a link the user made (and can take off); the others come from
    passages quoted in the note and paragraphs linked to a record."""
    docs = list(docs)
    ids = [d.pk for d in docs]
    case = catalog.case
    found = defaultdict(dict)

    def add(kind, qs, owners, manual=False):
        for obj in catalog.permitted_rows(kind, qs):
            dest = catalog.destination(kind, obj)
            for note in owners(obj):
                found[note].setdefault(dest["key"], {**dest, "manual": manual})

    own = {uid: pk for pk, uid in uuids_for(WorkingDocument.objects.filter(pk__in=ids)).items()}
    wanted = defaultdict(lambda: defaultdict(set))
    pairs = case.record_links.filter(
        Q(first_kind="draft", first_uuid__in=own) | Q(second_kind="draft", second_uuid__in=own)).order_by("pk")
    for link in pairs:
        ends = (link.first_kind, link.first_uuid), (link.second_kind, link.second_uuid)
        for (kind, uid), (other, target) in (ends, ends[::-1]):
            if kind == "draft" and uid in own and other in LINKABLE:
                wanted[other][target].add(own[uid])
    for kind, targets in wanted.items():
        qs = catalog.query(kind)
        into, owners = merges() if kind == "person" else {}, defaultdict(set)
        for uid, pk in pks_for_uuids(qs.model, targets).items():
            owners[resolve(pk, into)] |= targets[uid]
        add(kind, qs.filter(pk__in=owners), lambda obj: owners[obj.pk], manual=True)

    quoted = defaultdict(set)
    heads = {d.head_id: d.pk for d in docs}
    for head, item in DocumentSourceLink.objects.filter(revision_id__in=heads, version__in=catalog.versions).order_by(
            "position").values_list("revision_id", "version__evidence_item_id"):
        quoted[item].add(heads[head])
    if quoted:
        add("evidence", catalog.query("evidence").filter(pk__in=quoted), lambda obj: quoted[obj.pk])

    named = defaultdict(lambda: defaultdict(set))
    for note, kind, ref in NoteBlockLink.objects.filter(document_id__in=ids).values_list(
            "document_id", "target_kind", "target_ref"):
        named[_BLOCK_KINDS[kind]][ref.split(" p.")[0]].add(note)
    for kind, refs in named.items():
        for ref, notes in refs.items():
            try:
                _, obj = catalog.resolve(f"{kind}:{ref}")
            except Exception:  # noqa: BLE001 - Http404 or a reference that no longer names a record
                continue
            dest = catalog.destination(kind, obj)
            for note in notes:
                found[note].setdefault(dest["key"], {**dest, "manual": False})
    return {pk: list(found[pk].values()) for pk in ids}


def rows(user, catalog: Catalog, docs) -> list[dict]:
    docs = list(docs)
    links = links_of(catalog, docs)
    evaluator = policy.Evaluator(user, catalog.case)
    evaluator.prime(docs)
    out = []
    for doc in docs:
        decision = evaluator.evaluate(doc.head, policy.UI)
        out.append({
            "id": doc.pk,
            "title": policy.mask_names(doc.title, decision),
            "snippet": snippet(doc.title, doc.opening if hasattr(doc, "opening") else doc.head.text) if decision.allowed else "",
            "noted_at": doc.noted_at,
            "created_at": doc.created_at,
            "updated_at": doc.updated_at,
            "archived_at": doc.archived_at,
            "created_by": doc.created_by.get_username(),
            "revision": doc.head.number,
            "restricted": not decision.allowed,
            "url": f"/c/{catalog.case.code}/notes/{doc.pk}",
            "links": links[doc.pk],
        })
    return out


def about(catalog: Catalog, kind: str, obj):
    """The notes linked to one record, however they are linked, newest first."""
    keys = {d.get("key", "") for d in (*related(catalog, kind, obj), *manual_links(catalog, kind, obj))}
    ids = [int(k.partition(":")[2]) for k in keys if k.startswith("draft:")]
    return listing(notes_of(catalog.case).filter(pk__in=ids, archived_at=None)).order_by("-updated_at", "-pk")


# ------------------------------------------------------------------ the old single notes box


def _carried(case) -> dict:
    """What marks the note made from the old box: also which text it was, as an older copy may still change it."""
    text = case.notes.strip().replace("\r\n", "\n")
    return {**CARRIED, "text": hashlib.sha256(text.encode()).hexdigest()[:16]}


def earlier_text(case) -> bool:
    """True while the old notes box holds text that has not become a note."""
    return bool(case.notes.strip()) and not WorkingDocument.objects.filter(
        proceeding=case, derivation__contains=_carried(case)).exists()


def spare_copies(case) -> set[int]:
    """The old text carried over on two computers before they synchronised gives two equal notes. All but one are
    left out of the lists while nobody has touched them. Both computers choose the same one to keep."""
    made = defaultdict(list)
    for doc in WorkingDocument.objects.filter(proceeding=case, derivation__contains=CARRIED).select_related("head"):
        if doc.derivation.get("text"):
            made[doc.derivation["text"]].append(doc)
    spare = set()
    for docs in made.values():
        if len(docs) < 2:
            continue
        uuids = uuids_for(WorkingDocument.objects.filter(pk__in=[d.pk for d in docs]))
        linked = {uid for pair in case.record_links.filter(
            Q(first_uuid__in=uuids.values()) | Q(second_uuid__in=uuids.values())
        ).values_list("first_uuid", "second_uuid") for uid in pair}

        def touched(doc):
            return bool(doc.head.number > 1 or doc.noted_at or doc.archived_at or uuids.get(doc.pk) in linked)

        docs.sort(key=lambda d: (not touched(d), str(uuids.get(d.pk))))
        spare |= {d.pk for d in docs[1:] if not touched(d)}
    return spare


def _as_typed(text: str) -> str:
    """Plain text as Markdown that shows the same signs, spaces and line breaks."""
    text = re.sub(r"([\\`*_{}\[\]<>#|~&])", r"\\\1", text.strip().replace("\r\n", "\n"))
    text = re.sub(r"(?m)^[ \t]+", lambda m: "\u00a0" * len(m[0].expandtabs(4)), text)
    text = re.sub(r"(?m)^(\u00a0*)([-+=])", r"\1\\\2", text)  # not a list, a line or a heading
    text = re.sub(r"(?m)^(\u00a0*\d+)([.)])", r"\1\\\2", text)
    return re.sub(r"(?<!\n)\n(?!\n)", "  \n", text)


@transaction.atomic
def carry_over(case, user):
    """Make the old notes text the case's first note, once. The old field keeps its text, so nothing can be lost."""
    case = Proceeding.objects.select_for_update().get(pk=case.pk)
    if not earlier_text(case):
        return None
    return services.create_document(
        proceeding=case, user=user, title="Case notes", content=_as_typed(case.notes) + "\n",
        origin=WorkingDocument.Origin.BLANK, derivation=_carried(case),
    )
