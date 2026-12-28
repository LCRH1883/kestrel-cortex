"""A small, URL-free CSS vocabulary for the WACZ reading frame."""

import re


PROPERTIES = set("""
    color background-color font-family font-size font-style font-weight line-height letter-spacing
    word-spacing text-align text-decoration text-transform text-indent white-space vertical-align
    border border-width border-style border-color border-collapse border-spacing border-radius
    border-top border-bottom border-left border-right margin margin-top margin-bottom margin-left
    margin-right padding padding-top padding-bottom padding-left padding-right width height max-width
    min-width max-height list-style-type
""".split())
COMMENT = re.compile(r"/\*.*?(?:\*/|$)", re.S)
COLOR_FUNCTION = re.compile(r"(?:rgb|rgba|hsl|hsla)\([\d.% ,/+-]{1,80}\)", re.I)
SIMPLE_VALUE = re.compile(r"""[\w\s#.,%+/'"-]{1,160}""", re.ASCII)
SELECTOR = re.compile(r"[\w\s.*#,>+~-]{1,180}", re.ASCII)
REFERENCE = re.compile(r"""(?:url\(\s*["']?([^\s)'"]+)|@import\s+["']([^"']+))""", re.I)
MAX_RULES = 600


def declarations(source):
    kept = []
    omitted = False
    for decl in COMMENT.sub("", source).split(";"):
        if not decl.strip():
            continue
        key, _, value = decl.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "background":
            # A simple background color can be retained without accepting the image or shorthand grammar.
            key = "background-color"
        if key not in PROPERTIES or not SIMPLE_VALUE.fullmatch(COLOR_FUNCTION.sub("color", value)):
            omitted = True
            continue
        kept.append(f"{key}:{value}")
    return ";".join(kept), omitted


def stylesheet(source):
    """Keep flat rules with simple selectors. Skip nested rules and all at-rules as units."""
    clean = COMMENT.sub("", source)
    rules = []
    start = 0
    depth = 0
    body = 0
    selector = ""
    omitted = False
    for index, char in enumerate(clean):
        if char == "{":
            if depth == 0:
                selector = clean[start:index].strip()
                body = index + 1
            else:
                selector = ""
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if not depth:
                if SELECTOR.fullmatch(selector):
                    values, dropped = declarations(clean[body:index])
                    omitted |= dropped
                    if values:
                        rules.append(f"{selector}{{{values}}}")
                else:
                    omitted = True
                if len(rules) >= MAX_RULES:
                    return "".join(rules), True
                start = index + 1
        elif char == ";" and not depth:
            omitted = True
            start = index + 1
    return "".join(rules), omitted or bool(clean[start:].strip())


def referenced_urls(source):
    for match in REFERENCE.finditer(COMMENT.sub("", source)):
        yield match.group(1) or match.group(2)
