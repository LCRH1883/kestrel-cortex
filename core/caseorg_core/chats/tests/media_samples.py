"""Synthetic chat exports with media for tests: tiny images made with Pillow, a one-second silent WAV. Nothing real."""

import io
import wave
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from ..services import media_index
from .test_api import VAN, process, source_for

NB = " "
CHAT = (
    f"2024-10-13, 12:06{NB}a.m. - Alex Doe: Running late\n"
    f"2024-10-13, 12:07{NB}a.m. - Sam Lee: IMG-20241013-WA0001.jpg (file attached)\n"
    f"2024-10-13, 12:08{NB}a.m. - Sam Lee: PTT-20241013-WA0002.opus (file attached)\n"
    f"2024-10-13, 12:09{NB}a.m. - Alex Doe: IMG-20241013-WA0009.jpg (file attached)\n"
    f"2024-10-13, 12:11{NB}a.m. - Alex Doe: null\n"
    f"2024-10-14, 9:00{NB}a.m. - Sam Lee: <Media omitted>\n"
    f"2024-10-14, 9:05{NB}a.m. - Alex Doe: <Media omitted>\n"
    f"2024-10-15, 9:00{NB}a.m. - Sam Lee: <Media omitted>\n"
)
CHAT_NAME = "WhatsApp Chat with Sam Lee.txt"
PHOTO, VOICE = "IMG-20241013-WA0001.jpg", "PTT-20241013-WA0002.opus"


def jpeg(shade: int = 10, size=(64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (shade, 120, 255 - shade)).save(out, "JPEG")
    return out.getvalue()


def wav(seconds: float = 0.25) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(bytes(range(256)) * int(8000 * 2 * seconds / 256))
    return out.getvalue()


def default_files() -> dict[str, bytes]:
    return {
        PHOTO: jpeg(10), VOICE: wav(),  # named by messages 2 and 3 (the voice note is WAV bytes behind an .opus name)
        "IMG-20241014-WA0003.jpg": jpeg(30), "IMG-20241014-WA0004.jpg": jpeg(40),  # two files, two omitted that day
        "IMG-20241015-WA0005.jpg": jpeg(50), "IMG-20241015-WA0006.jpg": jpeg(60),  # two files, one omitted: no guess
    }


def make_zip(files: dict[str, bytes] | None = None, chat: str = CHAT, stored: tuple[str, ...] = ()) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(CHAT_NAME, chat.encode("utf-8"))
        for name, data in (default_files() if files is None else files).items():
            z.writestr(zipfile.ZipInfo(name), data,
                       compress_type=zipfile.ZIP_STORED if name in stored else zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def import_zip(client, data: bytes, proceeding: str = "C1", name: str = "export.zip") -> str:
    """Import a zip export, read it and list its files. Returns the evidence label."""
    form = {"files": [SimpleUploadedFile(name, data)], "proceeding": proceeding, "timezone": VAN}
    resp = client.post("/api/chats/import", form, format="multipart")
    assert resp.status_code == 200, resp.content
    label = resp.json()["results"][0]["label"]
    process(source_for(label))
    return label


def index(label: str, **kwargs) -> str:
    return media_index.run(source_for(label).id, **kwargs)
