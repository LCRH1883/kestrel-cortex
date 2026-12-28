"""Whether a line of an email is its sender's own statement, rather than quoted, forwarded or partial text."""

import re

from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review import policy

from . import link_text_matching

_ENDS = re.compile(r"(?:^|[\n.!?。！？])[ \t\"'”’)]*$")


def body_with(version, run, line: str) -> str | None:
    """The sender's own body holding this line, "" when it may be somebody else's words, None when it is not there."""
    sections = list(run.blocks.exclude(pk__in=policy.blocked_blocks(version, run, policy.UI)).filter(
        page__isnull=True, text__contains=line,
    ).values_list("block_type", "text")[:2])
    if not sections:
        return None
    return sections[0][1] if len(sections) == 1 and sections[0][0] == "body" else ""


def is_statement(body: str, line: str) -> bool:
    """The line is one complete statement of the body, and the only one like it."""
    cue = normalize_for_search(line).removesuffix(".").removesuffix("。").rstrip()
    return any(body[slice(*span)] == line for span in link_text_matching.passages(body, cue))


def is_whole_text(body: str, line: str) -> bool:
    """The line is one or more complete sentences of the body, cut off at neither end."""
    if not line.strip() or body.count(line) != 1:
        return False
    before, _, after = body.partition(line)
    return bool(_ENDS.search(before)) and (bool(_ENDS.search(line)) or not after.strip(" \t") or after.lstrip(" \t")[0] == "\n")
