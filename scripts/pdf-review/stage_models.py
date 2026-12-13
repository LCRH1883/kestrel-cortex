"""Prestage exact public model artifacts. This command never takes a document."""

import argparse
import runpy
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

worker = Path(__file__).resolve().parents[2] / "core/caseorg_core/extraction/pdf_review_worker.py"
pack = runpy.run_path(str(worker))


def stage(engine, root):
    for repo, rev, files in pack["MODELS"][engine]:
        for name, expected in files.items():
            target = pack["model_directory"](root / "models", repo) / name
            if pack["verified"](target, expected):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://huggingface.co/{repo}/resolve/{rev}/{name}"
            with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                file = Path(tmp) / "download"
                print(f"Fetching {repo}/{name}", flush=True)
                with urlopen(url, timeout=90) as response, file.open("wb") as out:
                    shutil.copyfileobj(response, out)
                if not pack["verified"](file, expected):
                    raise ValueError(f"Checksum mismatch for {repo}/{name}")
                file.replace(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=pack["MODELS"])
    parser.add_argument("pack", type=Path)
    args = parser.parse_args()
    stage(args.engine, args.pack)
