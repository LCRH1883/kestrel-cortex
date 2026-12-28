"""Use a freshly started desktop app the way a person would, with made-up data only: create the owner account, start
a case, add a scanned page in English and Korean, wait until its words can be read, and save an AI key in the
computer's password store. No AI provider is contacted.

Run it with the app's own Python while the app is open on an empty data folder:

    <app>/python/bin/python3 check_desktop_use.py http://127.0.0.1:PORT <app>/backend
"""

import http.cookiejar
import io
import json
import os
import sys
import time
import urllib.request
import uuid
from pathlib import Path

BASE, BACKEND = sys.argv[1].rstrip("/"), Path(sys.argv[2])
PASSWORD = f"check-{uuid.uuid4().hex}"
AI_KEY = "synthetic-check-key"  # made up; scripts/check-linux-desktop.sh looks for it in the app's files
COOKIES = http.cookiejar.CookieJar()
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(COOKIES)).open


def call(path, body=None, content_type="application/json", method=None):
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    request = urllib.request.Request(f"{BASE}/api/{path}", data=data, method=method)
    if request.get_method() != "GET":
        request.add_header("Content-Type", content_type)
        request.add_header("Origin", BASE)
        request.add_header("X-CSRFToken", next((c.value for c in COOKIES if "csrf" in c.name.lower()), ""))
    try:
        with OPEN(request, timeout=60) as answer:
            return json.loads(answer.read() or b"null")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{path}: {error.code} {error.read()[:500]!r}") from None


def scanned_page():
    """A PDF holding only a picture of text, so the words can come from OCR alone."""
    from PIL import Image, ImageDraw, ImageFont

    fonts = BACKEND / "core/caseorg_core/platform/fonts"
    page = Image.new("L", (1240, 1754), 255)
    draw = ImageDraw.Draw(page)
    latin = ImageFont.truetype(str(next(fonts.rglob("DejaVuSans.ttf"))), 44)
    korean = ImageFont.truetype(str(next(fonts.rglob("NotoSansCJK*-Regular*.otf"))), 44)
    draw.text((120, 200), "Synthetic agreement between two sample companies", font=latin, fill=0)
    draw.text((120, 320), "계약서 서울 회사", font=korean, fill=0)
    out = io.BytesIO()
    page.save(out, "PDF", resolution=150)
    return out.getvalue()


def upload(code, name, data):
    mark = uuid.uuid4().hex
    fields = {"proceeding": code, "request_id": str(uuid.uuid4())}
    body = ("".join(f'--{mark}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                    for key, value in fields.items()) +
            f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{mark}--\r\n".encode()
    return call("imports", body, f"multipart/form-data; boundary={mark}")


def save_ai_key():
    """Save, open and remove a made-up key. For this kind of provider the test only opens the key; it calls nobody."""
    profile = call("ai/profiles", {"name": "Synthetic check", "kind": "openai", "model_id": "synthetic",
                                   "api_key_env": "CORTEX_SYNTHETIC_CHECK_KEY"})
    path = f"ai/profiles/{profile['id']}"
    assert not profile["key"]["saved"] and not profile["key"]["problem"], f"before saving: {profile['key']}"
    assert not call(f"{path}/probe", {})["ok"], "a key was found before one was saved"
    saved = call(f"{path}/key", {"key": AI_KEY}, method="PUT")
    assert saved["key"]["saved"] and saved["key"]["source"] == "saved", f"after saving: {saved['key']}"
    assert AI_KEY not in json.dumps(saved), "the app returned the key"
    probe = call(f"{path}/probe", {})
    assert probe["ok"], f"the saved key could not be opened: {probe}"
    removed = call(f"{path}/key", method="DELETE")
    assert not removed["key"]["saved"] and not call(f"{path}/probe", {})["ok"], "the key was not removed"
    call(path, method="DELETE")
    print(f"    AI key saved in {saved['key']['place']}, opened and removed")


def main():
    assert call("setup")["needs_setup"], "the app already has an account; use an empty data folder"
    call("setup", {"username": "checker", "password": PASSWORD, "confirm_password": PASSWORD})
    health = call("health")
    checks = health.get("checks", health)
    for name in ("file_detection", "ocr", "ghostscript", "qpdf", "pg_tools"):
        assert checks[name]["ok"], f"{name}: {checks[name]}"
    print("    file detection, OCR and backup tools found")
    code = call("proceedings", {"label": "Synthetic check"})["code"]
    upload(code, "scan.pdf", scanned_page())
    label = call(f"proceedings/{code}/evidence")
    label = (label if isinstance(label, list) else label["results"])[0]["label"]
    print(f"    case {code} started, {label} added")
    text, deadline = "", time.monotonic() + 150
    while time.monotonic() < deadline:
        text = json.dumps(call(f"proceedings/{code}/evidence/{label}/versions/1/text"), ensure_ascii=False)
        if "agreement" in text:
            break
        time.sleep(3)
    assert "Synthetic agreement" in text and "계약서" in text, f"the page was not read: {text[:800]}"
    print("    scanned page read in English and Korean")
    if os.environ.get("CHECK_WITHOUT_AI_KEY"):
        print("    AI key NOT checked")
    else:
        save_ai_key()


if __name__ == "__main__":
    main()
