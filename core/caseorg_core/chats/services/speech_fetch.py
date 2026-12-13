"""Fetching a speech model's files from the public model site (Hugging Face) over HTTPS.

This is the only code of the transcript feature that talks to the network, and it only ever downloads: it sends a
model's public name and nothing about the user, the case or any evidence. It runs when the user asks for a model to
be downloaded and at no other time. A file is fetched from where an earlier attempt stopped (an HTTP range request).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from django.conf import settings

HUB = "https://huggingface.co"
TIMEOUT_S = 60
CHUNK = 1024 * 1024
AGENT = "speech-model-download"


class ModelError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class RemoteFile:
    name: str
    size: int
    sha256: str = ""  # stated by the site for its large files; blank when it states none


class HubFetcher:
    def _hub(self) -> str:
        return (getattr(settings, "SPEECH_MODEL_HUB", "") or HUB).rstrip("/")

    def _open(self, url: str, headers: dict | None = None):
        if not url.startswith("https://"):
            raise ModelError("Speech models are only downloaded over HTTPS.")
        request = urllib.request.Request(url, headers={"User-Agent": AGENT, **(headers or {})})  # noqa: S310
        return urllib.request.urlopen(request, timeout=TIMEOUT_S)  # noqa: S310 - https only, checked above

    def listing(self, repo: str, revision: str | None = None) -> tuple[str, list[RemoteFile]]:
        """(the exact revision, its files). ``revision`` pins a download that was begun earlier."""
        url = f"{self._hub()}/api/models/{quote(repo)}" + (f"/revision/{quote(revision)}" if revision else "")
        try:
            with self._open(f"{url}?blobs=true") as resp:
                data = json.load(resp)
            files = [RemoteFile(name=str(s["rfilename"]), size=int(s["size"]),
                                sha256=str((s.get("lfs") or {}).get("sha256") or ""))
                     for s in data["siblings"] if s.get("size") is not None]
            return str(data["sha"]), files
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ModelError("The list of the model's files could not be fetched. Check the internet connection and "
                             "start the download again.") from exc

    def fetch(self, repo: str, revision: str, name: str, dest: Path, offset: int,
              on_bytes: Callable[[int], None]) -> None:
        """Write the file to ``dest``, continuing after its first ``offset`` bytes. ``on_bytes`` is called after
        every chunk and may raise to stop; what was written stays for the next attempt."""
        url = f"{self._hub()}/{quote(repo)}/resolve/{quote(revision)}/{quote(name)}"
        try:
            with self._open(url, {"Range": f"bytes={offset}-"} if offset else None) as resp:
                # A site that ignores the range sends the whole file again (200): start the file over.
                with open(dest, "ab" if offset and resp.status == 206 else "wb") as out:
                    while chunk := resp.read(CHUNK):
                        out.write(chunk)
                        out.flush()
                        on_bytes(len(chunk))
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and offset:  # nothing after the offset: the file was already complete
                return
            raise ModelError(f"The download site refused {name} (HTTP {exc.code}).") from exc
        except OSError as exc:
            raise ModelError("The download was interrupted. What was downloaded is kept; start it again to go "
                             "on.") from exc
