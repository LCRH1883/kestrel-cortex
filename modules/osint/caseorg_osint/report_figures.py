"""Build recipient diagrams only from observations completely backed by the chosen source appendix."""
from math import cos, sin, tau

from .entity_scope import readable_entities
from .places import readable_places
from .relationships import readable_relationships
from .timeline import readable_events


def _references(row, numbers, extra=()):
    ids = {link.anchor_id for link in row.citations.all()}
    if not ids or not ids <= numbers.keys():
        return []
    return sorted({numbers[key] for key in ids} | set(extra))


def _date(event):
    start = event.date_start.isoformat()
    date = {"year": start[:4], "month": start[:7], "range": start + " – " + event.date_end.isoformat()}.get(
        event.precision, start)
    return ("Approx. " if event.approximate else "") + date


def _map(points):
    # Fit a local longitude chart across the smallest arc, including either side of 180°.
    longitudes = sorted(p.longitude for p, _ in points)
    gaps = [(b - a, b) for a, b in zip(longitudes, longitudes[1:])]
    _, west = max([*gaps, (360 + longitudes[0] - longitudes[-1], longitudes[0])])
    span = max((lon - west) % 360 for lon in longitudes)
    north = max(p.latitude for p, _ in points)
    south = min(p.latitude for p, _ in points)
    scale = min(146 / max(span, 0.000001), 66 / max(north - south, 0.000001))
    nodes, positions, rows = [], {}, []
    for place, refs in points:
        x = 85 + ((place.longitude - west) % 360 - span / 2) * scale
        y = 42 + ((north + south) / 2 - place.latitude) * scale
        coordinate = (place.latitude, place.longitude)
        if coordinate not in positions:
            nodes.append([round(x, 3), round(y, 3)])
            positions[coordinate] = len(nodes)
        label = f"{positions[coordinate]}. {place.title} · {place.latitude}°, {place.longitude}°"
        if place.radius_km:
            label += f" · approximate centre, radius {place.radius_km:g} km"
        rows.append({"text": label, "refs": refs})
    return {"heading": "Location map", "caption": "North up · latitude and longitude · nearby markers may overlap",
            "nodes": nodes, "edges": [], "rows": rows}


def _network(edges):
    indices, rows, lines = {}, [], []
    for rel, refs in edges:
        a = indices.setdefault(rel.source_id, len(indices) + 1)
        b = indices.setdefault(rel.target_id, len(indices) + 1)
        lines.append([a, b])
        label = f"{a}. {rel.source.label} → {b}. {rel.target.label} · {rel.kind} · {rel.confidence} confidence"
        rows.append({"text": label, "refs": refs})
    angles = [tau * i / len(indices) for i in range(len(indices))]
    nodes = [[round(85 + 72 * cos(t), 3), round(42 + 34 * sin(t), 3)] for t in angles]
    return {"heading": "Relationship graph", "caption": "Numbers identify observations. The key gives direction.",
            "nodes": nodes, "edges": lines, "rows": rows}


def figures(inv, user, sources, template):
    numbers = {pk: source["number"] for pk, source in sources.items()}
    entities = {}
    for entity in readable_entities(inv, user, for_report=True).filter(anchor_id__in=numbers):
        ids = {entity.anchor_id, entity.identifier_anchor_id} - {None}
        if ids <= numbers.keys():
            entities[entity.pk] = {numbers[i] for i in ids}
    edges = {}
    relationships = readable_relationships(inv, user, for_report=True).filter(
        source_id__in=entities, target_id__in=entities)
    for rel in relationships.select_related("source", "target").prefetch_related("citations").order_by("pk"):
        refs = _references(rel, numbers, entities[rel.source_id] | entities[rel.target_id])
        if refs:
            edges[rel.pk] = (rel, refs)
    events, timeline = {}, []
    for event in readable_events(inv, user).prefetch_related("citations").order_by("date_start", "pk"):
        if event.relationship_id and event.relationship_id not in edges:
            continue
        refs = _references(event, numbers, edges[event.relationship_id][1] if event.relationship_id else ())
        if refs:
            events[event.pk] = refs
            if event.date_start:
                timeline.append({"text": f"{_date(event)} · {event.title} · {event.confidence} confidence", "refs": refs})
    charts = []
    if timeline:
        charts.append({"heading": "Timeline", "caption": "First 30 dated events" if len(timeline) > 30 else "Dated events",
                       "rows": timeline[:30], "nodes": [], "edges": []})
    if template == "chronology":
        return charts
    points = []
    for place in readable_places(inv, user).exclude(precision="unknown").prefetch_related("citations").order_by("pk"):
        if (place.entity_id and place.entity_id not in entities) or (place.event_id and place.event_id not in events):
            continue
        extra = entities.get(place.entity_id, set()) | set(events.get(place.event_id, []))
        refs = _references(place, numbers, extra)
        if refs:
            points.append((place, refs))
    if points:
        charts.append(_map(points[:12]))
    if edges:
        charts.append(_network(list(edges.values())[:12]))
    return charts


def draw_figures(pdf, charts, links):
    for chart in charts:
        pdf.add_page()
        pdf.heading(chart["heading"])
        pdf.paragraph(chart["caption"], size=10)
        if chart["nodes"]:
            top = pdf.get_y() + 3
            pdf.set_draw_color(198, 211, 220)
            pdf.set_fill_color(246, 249, 251)
            pdf.rect(20, top, 170, 84, style="DF")
            if not chart["edges"]:
                for x in range(1, 8):
                    pdf.line(20 + x * 170 / 8, top, 20 + x * 170 / 8, top + 84)
                for y in range(1, 4):
                    pdf.line(20, top + y * 21, 190, top + y * 21)
            pdf.set_draw_color(66, 107, 131)
            for a, b in chart["edges"]:
                x, y = chart["nodes"][a - 1]
                u, v = chart["nodes"][b - 1]
                pdf.line(20 + x, top + y, 20 + u, top + v)
            pdf.set_fill_color(28, 79, 110)
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("Body", style="B", size=9)
            for number, (x, y) in enumerate(chart["nodes"], 1):
                pdf.ellipse(16 + x, top + y - 4, 8, 8, style="F")
                pdf.set_xy(16 + x, top + y - 4)
                pdf.cell(8, 8, str(number), align="C")
            pdf.set_y(top + 90)
        for item in chart["rows"]:
            pdf.paragraph(item["text"], size=10)
            for number in item["refs"]:
                pdf.set_text_color(26, 74, 111)
                pdf.write(5, f"[{number}] ", link=links[number])
            pdf.ln(7)
