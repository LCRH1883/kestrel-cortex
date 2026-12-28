"""Constrain the local model to candidate shapes possible in the supplied brief."""

from caseorg_core.ai.services.left_out import NOTE
from caseorg_core.ai.services.local_schema import TEXT, array, choice, fields
from caseorg_core.chronology.models import EventRelation


def references(record):
    quotes = {}
    refs = set()

    def walk(node):
        if isinstance(node, dict):
            unread = node.get("quote") == NOTE  # the AI was not given this passage, so it cannot choose it
            for key in ("ref", "anchor"):
                if isinstance(node.get(key), str) and not unread:
                    refs.add(node[key])
            if node.get("anchor") and node.get("quote") and not unread:
                quotes[node["anchor"]] = node["quote"]
                if node.get("label"):
                    refs.add(f'item:{node["label"]}')
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(record)
    return refs, quotes


def response_format(refs, quotes):
    def ids(*kinds):
        return sorted(ref for ref in refs if ref.partition(":")[0] in kinds)

    def typed(*kinds):
        return {"anyOf": [fields(kind=choice([k]), id=choice([v.partition(":")[2] for v in ids(k)]))
                          for k in kinds if ids(k)]}

    events, anchors = ids("event"), sorted(quotes)
    shapes = []

    def add(kind, payload, *, cited=False):
        if cited:
            shapes.append(fields(kind=choice([kind]), source=choice(anchors), payload=payload))
        else:
            shapes.append(fields(kind=choice([kind]), payload=payload, rationale=TEXT))

    if anchors:
        for k in ("claim", "event", "element"):
            if ids(k):
                add("proposition", fields(**{k: choice(ids(k))}), cited=True)
        add("event", fields(), cited=True)
        if events:
            date = fields(precision=choice(["day", "month", "year"]), date_start=TEXT)
            add("date_assertion", fields(event=choice(events), date=date, date_text=TEXT), cited=True)
        if len(anchors) > 1:
            add("inconsistency", fields(a=choice(anchors), b=choice(anchors), note=TEXT))
        if len(ids("item")) > 1:
            add("common_origin", fields(items={**array(choice(ids("item")), 3), "minItems": 2}, basis=TEXT))
    if len(events) > 1:
        add("event_relation", fields(from_event=choice(events), to_event=choice(events),
                                     relation_type=choice(EventRelation.Kind.values)))
    if events and ids("incident"):
        add("incident_link", fields(event=choice(events), incident=choice(ids("incident"))))
    if events:
        add("key_event", fields(event=choice(events), explanation=TEXT))
    if ids("prop", "use", "inference") and ids("claim", "element", "prop"):
        group = fields(kind=choice(["joint"]), premises={**array(typed("prop", "use", "inference"), 3), "minItems": 1})
        add("inference", fields(conclusion=typed("claim", "element", "prop"),
                                groups={**array(group, 1), "minItems": 1}, reasoning=TEXT))
    add("search_term", fields(term=TEXT, target=choice(ids("event", "claim", "incident", "prop", "element"))))
    return array({"anyOf": shapes}, 3)


def grounded(candidate, refs, quotes, record):
    """For factual suggestions the model selects the passage. The server supplies the actual wording."""
    kind = candidate.get("kind")
    if kind == "search_term":
        payload = candidate.get("payload")
        term = payload.get("term") if isinstance(payload, dict) else None
        if not isinstance(term, str) or not 1 <= len(term.split()) <= 6 or not contains(record, term.casefold()):
            return None
        # The model sometimes called an alias a verbatim quote from a different document.
        candidate = {"kind": kind, "payload": payload}
    if kind in ("proposition", "event", "date_assertion"):
        source = candidate.get("source")
        payload = candidate.get("payload")
        if not isinstance(source, str) or source not in quotes or not isinstance(payload, dict):
            return None
        quote = quotes[source]
        if kind == "proposition":
            payload = {**payload, "text": quote}
        elif kind == "event":
            payload = {"description": quote, "date": {"precision": "unknown"}}
        else:
            date_text = payload.get("date_text")
            if not isinstance(date_text, str) or not date_text.strip() or date_text not in quote:
                return None
        candidate = {"kind": kind, "payload": payload, "citations": [{"ref": source, "role": "describes"}]}
    return candidate if in_scope(candidate, refs) else None


def contains(node, term):
    if isinstance(node, dict):
        return any(contains(value, term) for value in node.values())
    if isinstance(node, list):
        return any(contains(value, term) for value in node)
    return isinstance(node, str) and term in node.casefold()


def in_scope(candidate, refs):
    """Recheck model-selected references independently of constrained decoding."""
    payload = candidate.get("payload")
    if not isinstance(payload, dict):
        return False
    keys = ("claim", "event", "element", "incident", "from_event", "to_event", "a", "b", "target")
    selected = [payload[k] for k in keys if k in payload]
    try:
        selected.extend(payload.get("items", []))
        selected.extend(payload.get("elements", []))
        selected.extend(c["ref"] for c in candidate.get("citations", []))
        if candidate.get("kind") == "inference":
            steps = [payload["conclusion"]] + [v for g in payload["groups"] for v in g["premises"]]
            selected.extend(f'{v["kind"]}:{v["id"]}' for v in steps)
        return bool(selected) and all(v in refs for v in selected)
    except (KeyError, TypeError):
        return False
