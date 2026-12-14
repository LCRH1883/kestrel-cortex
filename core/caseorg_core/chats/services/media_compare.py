"""Check confirmed attachments in the readings being compared, keeping saved results immutable."""

from __future__ import annotations

from collections import defaultdict

from django.db.models import OuterRef, Subquery

from ..models import ChatMediaFile, ChatMediaLink, ChatSource
from . import compare as engine
from . import media_links, visible


def input_access(proceeding, source_ids):
    """The visible paths for each chat, plus whether any paths are withheld for older snapshots."""
    allowed = visible.media(proceeding).filter(pk=OuterRef("pk"))
    files = (ChatMediaFile.objects.filter(source_id__in=source_ids)
             .annotate(available_path=Subquery(allowed.values("path_sha256"))))
    paths = defaultdict(set)
    for source_id, key in files.values_list("source_id", "available_path").iterator():
        paths[source_id].add(key)
    return paths


def available(comparison, paths) -> bool:
    """Never show a frozen match, difference or digest without its inputs."""
    used = comparison.summary.get("media_inputs")
    for side, source in (("a", comparison.source_a_id), ("b", comparison.source_b_id)):
        if used is None:
            # Old snapshots have no file identities. Earlier text-only results recompute their checks.
            if comparison.summary.get("attachments") and (not paths[source] or None in paths[source]):
                return False
        elif not paths[source].issuperset(used[side]):
            return False
    return True


def files(proceeding, source: ChatSource, run_id, inputs=None) -> dict[tuple[int, str], set[str | None]]:
    """Group by message in this reading. A withheld digest prevents a partial file set matching."""
    allowed = visible.media(proceeding).filter(pk=OuterRef("media_id"), source=source)
    qs = (ChatMediaLink.objects.filter(source=source, status=ChatMediaLink.Status.CONFIRMED)
          .only("seq", "raw_sha256").annotate(digest=Subquery(allowed.values("sha256"))))
    if inputs is not None:
        qs = qs.annotate(input_path=Subquery(allowed.values("path_sha256")))
    links = list(qs)
    at = media_links.resolve(links, run_id)
    out = defaultdict(set)
    for link in links:
        if link.pk in at:
            key = (at[link.pk], link.raw_sha256)
            out[key].add(link.digest)
            if inputs is not None and link.input_path is not None:
                inputs[key].add(link.input_path)
    return out


def discrepancy(left, right):
    """A comparison needs confirmed files on both sides. Never infer equality from a hidden file."""
    if left and right:
        if None in left or None in right:
            return engine.MEDIA_UNAVAILABLE
        if left != right:
            return engine.MEDIA_DIFFERS
    return None


def annotate(proceeding, rows: list[dict], a: ChatSource, b: ChatSource, run_a, run_b, *, capture=None) -> None:
    paths_a, paths_b = defaultdict(set), defaultdict(set)
    files_a = files(proceeding, a, run_a, paths_a if capture is not None else None)
    files_b = files(proceeding, b, run_b, paths_b if capture is not None else None) if files_a else {}
    if not files_b:
        return
    for row in rows:
        ma, mb = row.get("a"), row.get("b")
        if not ma or not mb:
            continue
        ka, kb = (ma["seq"], ma["sha256"]), (mb["seq"], mb["sha256"])
        fa, fb = files_a.get(ka), files_b.get(kb)
        if not fa or not fb:
            continue
        status = discrepancy(fa, fb)
        if status and row["status"] == engine.IDENTICAL:
            row.update(status=status, label=engine.LABELS[status])
        if status == engine.MEDIA_UNAVAILABLE:
            row["media"] = {"same": None, "text": "A file is unavailable in this case"}
            continue
        if capture is not None:
            capture["a"].update(paths_a[ka])
            capture["b"].update(paths_b[kb])
        if status == engine.MEDIA_DIFFERS:
            row["file_hashes"] = {"a": sorted(fa), "b": sorted(fb)}
        row["media"] = {"same": status is None,
                        "text": "Different file (sha256 differs)" if status else "Same file (equal sha256)"}
