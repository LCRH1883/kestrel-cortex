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

from . import pdf_review_worker as worker

logger = logging.getLogger(__name__)
SANDBOX = Path("/usr/bin/sandbox-exec")
SCRIPT = Path(worker.__file__).resolve()
TIMEOUT = 105
FEATURES = {"layout": rollout.Feature.PDF_LAYOUT, "ocr": rollout.Feature.ALTERNATE_OCR}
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


def engine_enabled(engine):
    return engine in FEATURES and rollout.enabled(FEATURES[engine])


def pack_for(engine):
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
    executable = root / "venv/bin/python"
    with tempfile.TemporaryDirectory(prefix="cortex-pdf-review-") as name:
        work = Path(name).resolve()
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
    return value
