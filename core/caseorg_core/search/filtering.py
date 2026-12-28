"""Words that only leave records out, next to filters that select them: ``person:"Example Company" NOT draft``."""

from __future__ import annotations

from django.db.models import BooleanField, Q
from django.db.models.expressions import RawSQL

from . import operators


def matching_keys(user, sc, words: str, wanted: set[str], registered: dict,
                  allowed: set[str]) -> tuple[set[str], list[str]]:
    """The selected records that contain any of ``words``, and the record kinds that could not be read.

    ``words`` is the ``OR`` query from ``operators.only_exclusions``. An evidence item or message contains a word when
    its text, name or label does. Passages are not capped: a missed match would show a record the user left out.
    """
    from caseorg_core.correspondence.services import visibility

    from . import service

    bq = operators.boolean(f"({words})")[0]
    hits = service.items_text(sc, words, "text", bq) + service.case_records(sc.proceeding, "text", words, wanted, bq)
    found, errors = service._provider_results(user, sc.proceeding, words, "text", wanted, registered, bq,
                                              operators.Selection(keys=allowed))
    keys = {operators.result_key(hit) for hit in [*hits, *found]}

    blocks = service.SourceBlock.objects.filter(run_id__in=sc.run_ids)
    if sc.out_of_scope is not None:
        blocks = blocks.exclude(pk__in=sc.out_of_scope.values("block_id"))
    if service.has_cjk(words):  # the 'simple' configuration does not split these into words
        contains = Q(pk__in=[])
        for part in words.split(" OR "):
            contains |= Q(search_text__contains=part.partition('"~')[0].strip('"*'))
        blocks = blocks.filter(contains)
    else:
        blocks = blocks.filter(RawSQL(f"{service.TSV_BLOCK} @@ {service.BOOL_TSQ}", [bq.tsquery],
                                      output_field=BooleanField()))
    versions = blocks.order_by().values_list("run__version_id", flat=True).distinct()
    items = {sc.versions[v].evidence_item_id for v in versions if v in sc.versions}
    items |= {int(key.removeprefix("item:")) for key in keys if key.startswith("item:")}
    messages = {int(key.removeprefix("correspondence:")) for key in keys if key.startswith("correspondence:")}
    # A message and the evidence item that holds it are one document: leave out both.
    for message, item in visibility.mailbox(sc.proceeding).filter(
            Q(id__in=messages) | Q(evidence_item_id__in=items)).values_list("id", "evidence_item_id"):
        messages.add(message)
        items.add(item)
    return keys | {f"item:{i}" for i in items} | {f"correspondence:{m}" for m in messages}, errors
