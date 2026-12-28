"""Launch only an explicitly staged worker, with OS-enforced isolation."""

import hashlib
import io
import json
import logging
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

import pikepdf
from django.conf import settings

from caseorg_core.platform import document_intelligence as rollout

from . import pdf_handwriting
from . import pdf_review_worker as worker, pdf_vision

logger = logging.getLogger(__name__)
SANDBOX = Path("/usr/bin/sandbox-exec")
SCRIPT = Path(worker.__file__).resolve()
TIMEOUT = 105
FEATURES = {"scan": rollout.Feature.ALTERNATE_OCR, "layout": rollout.Feature.PDF_LAYOUT, "ocr": rollout.Feature.ALTERNATE_OCR}
PROFILE = """
(version 1)
(deny default)
(import "system.sb")
(allow sysctl-read process-fork mach-lookup file-read-metadata)
(allow process-exec (literal (param "ENTRY")) (literal (param "INTERPRETER"))
  (literal "/bin/sh") (literal "/usr/sbin/sysctl") (literal "/usr/bin/grep"))
(allow file-read*
  (subpath "/System") (subpath "/usr/lib") (subpath "/usr/share") (subpath "/private/var/db/dyld")
  (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom") (literal "/private/etc/apache2/mime.types")
  (subpath (param "PYTHON")) (subpath (param "VENV")) (subpath (param "MODELS"))
  (literal (param "WORKER")) (subpath (param "WORK")))
(allow file-write* (literal "/dev/null") (subpath (param "WORK")))
(deny network*)
"""


class ReviewUnavailable(Exception):
    """An operator action or a different page is needed. Never contains source text."""


class ReviewLineIssue(ReviewUnavailable):
    """Zero-based location within a proposed reading, with no document text."""

    def __init__(self, message, line, *, suggestions=()):
        self.line = line
        self.suggestions = suggestions
        super().__init__(f"Line {line + 1}. {message}")


def engine_enabled(engine):
    return engine in FEATURES and rollout.enabled(FEATURES[engine])


def pack_for(engine):
    if engine == "scan" and engine_enabled(engine):
        from . import pdf_scan
        return pdf_scan.available()
    if not engine_enabled(engine) or sys.platform != "darwin" or platform.machine() != "arm64" or not SANDBOX.is_file():
        return None
    value = getattr(settings, f"CASEORG_PDF_{engine.upper()}_PACK", "")
    if not value or not Path(value).is_absolute():
        return None
    root = Path(value).resolve()
    executable = root / "venv/bin/python"
    interpreter = executable.resolve()
    base = Path(sys.base_prefix).resolve()
    vault = Path(settings.VAULT_DIR).resolve()
    if engine == "ocr" and root.suffix == ".app":
        if root.is_relative_to(vault) or vault.is_relative_to(root):
            return None
        return root if pdf_vision.verified_app(root) else None
    if (not executable.is_file() or not interpreter.is_relative_to(base)
            or any(path.resolve() != path or vault.is_relative_to(path) or path.is_relative_to(vault)
                   for path in (root / "venv", root / "models", base))
            or not (root / "models").is_dir()):
        return None
    return root


def require_pack(engine):
    if not engine_enabled(engine):
        raise ReviewUnavailable("This PDF review engine is disabled on this installation.")
    root = pack_for(engine)
    if root is None:
        raise ReviewUnavailable("This optional PDF engine is not configured for isolated local use.")
    return root


def read_page(blob, page: int) -> bytes:
    if blob.size > worker.MAX_INPUT:
        raise ReviewUnavailable("The displayed PDF exceeds the 20 MiB pilot limit.")
    source = blob.path
    try:
        with source.open("rb") as stream:
            contents = stream.read(worker.MAX_INPUT + 1)
        if len(contents) > worker.MAX_INPUT or hashlib.sha256(contents).hexdigest() != blob.sha256:
            raise ReviewUnavailable("The displayed PDF bytes could not be verified.")
        with pikepdf.open(io.BytesIO(contents)) as document, pikepdf.Pdf.new() as selected:
            if not 1 <= page <= len(document.pages):
                raise ReviewUnavailable("This page is no longer in the displayed PDF.")
            selected.pages.append(document.pages[page - 1])
            obj = selected.pages[0].obj
            for key in ("/AA", "/Annots", "/Metadata", "/PieceInfo", "/Thumb", "/B"):
                if key in obj:
                    del obj[key]
            output = io.BytesIO()
            selected.save(output)
    except (pikepdf.PdfError, OSError) as exc:
        raise ReviewUnavailable("The displayed PDF could not be read and verified.") from exc
    if output.tell() > worker.MAX_INPUT:
        raise ReviewUnavailable("The selected page exceeds the pilot limit.")
    return output.getvalue()


def infer(engine, page: bytes) -> dict:
    root = require_pack(engine)
    if engine == "scan":
        from . import pdf_scan
        return pdf_scan.read(page)
    native = engine == "ocr" and root.suffix == ".app"
    executable = root / "venv/bin/python"
    with tempfile.TemporaryDirectory(prefix="cortex-pdf-review-") as name:
        work = Path(name).resolve()
        if native:
            # The signed native app has its own macOS App Sandbox. It receives
            # only stdin, with neither network nor user-file entitlements.
            args = [str(root / pdf_vision.BINARY)]
            port = str(getattr(settings, "CASEORG_PDF_NOTE_PORT", ""))
            enabled = port.isascii() and port.isdigit() and len(port) <= 5 and 1 <= int(port) <= 65535
            if enabled:
                args.append("--note")
                if getattr(settings, "CASEORG_PDF_CURSIVE", False):
                    args.append("--cursive")
        else:
            args = [str(SANDBOX), "-p", PROFILE]
            for key, value in {
                "ENTRY": executable, "INTERPRETER": executable.resolve(), "PYTHON": Path(sys.base_prefix).resolve(),
                "VENV": root / "venv", "MODELS": root / "models", "WORKER": SCRIPT, "WORK": work,
            }.items():
                args += ["-D", f"{key}={value}"]
            args += [str(executable), "-I", "-B", str(SCRIPT), engine, str(root / "models")]
        env = {
            "HOME": str(work), "TMPDIR": str(work), "PATH": "/usr/bin:/bin:/usr/sbin",
            "LC_CTYPE": "UTF-8", "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1", "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
            "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2",
        }
        try:
            with (work / "response.json").open("w+b") as response:
                result = subprocess.run(args, input=page, stdout=response, stderr=subprocess.DEVNULL,
                                        timeout=TIMEOUT, cwd=work, env=env)
                if result.returncode or response.tell() > worker.MAX_OUTPUT:
                    logger.warning("Optional PDF engine %s stopped with status %s", engine, result.returncode)
                    raise ReviewUnavailable("The local PDF engine failed. Check its installation and model pack.")
                response.seek(0)
                value = json.load(response)
        except subprocess.TimeoutExpired:
            raise ReviewUnavailable("The local PDF engine timed out.") from None
        except (OSError, ValueError, RecursionError):
            raise ReviewUnavailable("The local PDF engine did not return a usable response.") from None
    if not isinstance(value, dict):
        raise ReviewUnavailable("The local PDF engine did not return a usable response.")
    if native:
        image = value.pop("note", None)
        value.pop("cursive", None)
        value.pop("note_model", None)
        if not (enabled and getattr(settings, "CASEORG_PDF_CURSIVE", False)):
            value.pop("fullPage", None)
        if enabled and image:
            pdf_handwriting.refine(value, image, int(port))
        # A contrast-only line needs independent corroboration before preview.
        if isinstance(value.get("lines"), list):
            value["lines"] = [line for line in value["lines"] if not line.get("recovered")
                              or (line.get("original") and value.get("note_model"))]
        value["vision_sha256"] = settings.CASEORG_PDF_VISION_SHA256
    return value
