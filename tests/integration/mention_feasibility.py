"""Compare spaCy phrase matching with the app's dictionary matcher on synthetic English and Korean passages.

Dictionary-only feasibility for document intelligence M3. No trained pipeline, no downloaded weights and no
network: run it in a container started with ``--network none`` (see mention-feasibility.sh); outbound sockets are
also refused inside the process. spaCy is installed in a separate directory passed as ``--deps`` and is never
part of the app's requirements. Prints one JSON report and exits non-zero if any check fails.

    python -I -B mention_feasibility.py --deps DIR --core CORE_DIR
"""

import argparse
import json
import resource
import socket
import sys
import time
from importlib import metadata

# Synthetic people. Party 1 and 2 share the surname Kim and both have a "Kim" alias; party 3 shares 서연.
TERMS = [
    (1, "Kim Seo-yeon"), (1, "Ms Kim"), (1, "김서연"), (1, "서연씨"),
    (2, "Kim Min-jun"), (2, "Mr. Kim"), (2, "김민준"), (3, "박서연"), (4, "Robin Park"),
]
REJECTED = [(2, "Mr. Kim")]
PASSAGES = {
    "en-homonyms": "Ms Kim emailed Kim Min-jun on 03/04/2025 about invoice INV-2207; Kimberly was copied.",
    "en-case-spacing": "KIM SEO-YEON met robin   park on 4 March. Robinson was not there.",
    "ko-particles": "김서연이가 어제 서연씨에게 전화했다. 박서연에게는 연락하지 않았다.",
    "ko-honorifics-dates": "김서연 선생님과 김민준 대리가 2025년 3월 4일 만났고 13/04/25 다시 만났다.",
    "mixed-emoji": "😀 김서연(Kim Seo-yeon)님이 Mr. Kim 에게 2025. 3. 4. 보냈다.",
}
# AGPL-3.0-compatible licence families, matched against License-Expression, License or classifiers.
COMPATIBLE = ("MIT", "BSD", "Apache", "PSF", "Python Software Foundation", "ISC", "MPL-2.0",
              "Mozilla Public License 2.0", "Unlicense", "Zlib", "HPND", "CC0")
blocked = []


def refuse_network():
    def deny(*args, **kwargs):
        blocked.append(str(args[1] if len(args) > 1 else args[:1])[:80])
        raise OSError("network disabled for this check")
    socket.socket.connect = socket.socket.connect_ex = deny
    socket.create_connection = deny
    socket.getaddrinfo = deny


def licences(deps):
    out, unknown = {}, []
    for dist in metadata.distributions(path=[deps]):
        meta = dist.metadata
        found = [meta.get("License-Expression") or "", (meta.get("License") or "").splitlines()[0][:80] if meta.get(
            "License") else ""] + [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License")]
        text = "; ".join(sorted({f for f in found if f}))
        out[f"{meta['Name']}=={dist.version}"] = text or "not stated"
        if not any(word in text for word in COMPATIBLE):
            unknown.append(meta["Name"])
    return out, sorted(unknown)


def spacy_names(nlp, text, index):
    from spacy.matcher import PhraseMatcher
    from spacy.util import filter_spans

    matcher = PhraseMatcher(nlp.vocab, attr="LOWER")
    for term, ids in index.items():
        matcher.add(term, [nlp.make_doc(term)])
    doc = nlp(text)
    spans = filter_spans([doc[s:e] for _, s, e in matcher(doc)])  # longest, non-overlapping, like the app
    return sorted({(span.start_char, span.end_char, span.text) for span in spans}), [t.text for t in doc]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--deps", required=True)
    parser.add_argument("--core", required=True)
    args = parser.parse_args()
    sys.path[:0] = [args.deps, args.core]
    refuse_network()
    failures = []

    from caseorg_core.ai.services.mention_candidates import NameTerm, name_index, scan

    started = time.perf_counter()
    import spacy
    import spacy.util

    models = sorted(spacy.util.get_installed_models())
    if models:
        failures.append(f"trained pipelines installed: {models}")
    nlp = {"en": spacy.blank("en"),
           "ko": spacy.blank("ko", config={"nlp": {"tokenizer": {"@tokenizers": "spacy.Tokenizer.v1"}}})}
    try:
        spacy.blank("ko")
        default_korean = "available"
    except Exception as exc:  # the default Korean tokenizer needs MeCab, which is not installed
        default_korean = f"unavailable: {type(exc).__name__}"
    loaded = time.perf_counter() - started

    index = name_index([NameTerm(*t) for t in TERMS], rejected=REJECTED)
    passages = {}
    for key, text in PASSAGES.items():
        t0 = time.perf_counter()
        ours = scan(text, index)
        t1 = time.perf_counter()
        theirs, tokens = spacy_names(nlp["ko" if key.startswith(("ko", "mixed")) else "en"], text, index)
        t2 = time.perf_counter()
        dictionary = [(m.start, m.end, m.written) for m in ours.mentions if m.kind == "name"]
        for start, end, written in dictionary + theirs:
            if text[start:end] != written:
                failures.append(f"{key}: offset {start}-{end} does not match {written!r}")
        passages[key] = {
            "dictionary_names": [[s, e, w, list(index[" ".join(w.casefold().split())])] for s, e, w in dictionary],
            "dictionary_dates": [[m.written, list(m.readings), m.precision] for m in ours.mentions if m.kind == "date"],
            "spacy_names": [list(x) for x in theirs],
            "missed_by_spacy": [w for s, e, w in dictionary if (s, e, w) not in theirs],
            "extra_in_spacy": [w for s, e, w in theirs if (s, e, w) not in dictionary],
            "spacy_tokens": tokens,
            "ms": {"dictionary": round((t1 - t0) * 1000, 3), "spacy": round((t2 - t1) * 1000, 3)},
        }
    found, unknown = licences(args.deps)
    if unknown:
        failures.append(f"licence needs review: {', '.join(unknown)}")
    if blocked:
        failures.append(f"network attempts: {blocked}")
    scale = 1024 if sys.platform == "darwin" else 1
    report = {
        "system": [sys.platform, sys.version.split()[0]], "spacy": spacy.__version__,
        "trained_pipelines": models, "default_korean_tokenizer": default_korean,
        "load_seconds": round(loaded, 3), "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // scale,
        "network_attempts": blocked, "passages": passages, "licences": found, "failures": failures,
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
