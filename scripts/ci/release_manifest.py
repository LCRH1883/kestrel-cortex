"""Create a standalone updater manifest for the exact GitHub Release that hosts it."""

import datetime
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote


# The standalone GitHub release channel is independent of the optional
# runtime feed. Keep the publication guard even on an offline-only build.
GITHUB_CHANNEL = "https://github.com/lcrh1883/kestrel-cortex/releases/latest/download/stable.json"


def generate(artifacts: Path, output: Path, *, version: str, repo: str, release: bool, endpoints: list[str]):
    if release and f"https://github.com/{repo}/releases/latest/download/stable.json" not in (endpoints or [GITHUB_CHANNEL]):
        raise ValueError("Updater URL does not match the release repository")
    tag = quote(f"legal/v{version}", safe="")
    base = f"https://github.com/{repo}/releases/download/{tag}"
    platforms = {}
    checksums = []
    for folder in sorted(artifacts.glob("desktop-*")):
        platform = folder.name.removeprefix("desktop-")
        for path in sorted(folder.iterdir()):
            if not path.is_file():
                continue
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            checksums.append(f"{digest}  {path.name}")
            if path.suffix != ".sig":
                continue
            archive = path.with_suffix("")
            signature = path.read_text().strip()
            if not signature or not archive.is_file() or platform in platforms:
                raise ValueError(f"Missing or ambiguous update artifact for {platform}")
            platforms[platform] = {"signature": signature, "url": f"{base}/{quote(archive.name)}"}

    if release and "darwin-aarch64" not in platforms:
        raise ValueError("Missing signed Mac updater")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "version": version,
        "notes": f"Cortex Case {version}",
        "pub_date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": platforms,
    }
    (output / "stable.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (output / "SHA256SUMS.txt").write_text("".join(f"{line}\n" for line in checksums))


if __name__ == "__main__":
    config = json.loads(Path("apps/legal/desktop/src-tauri/tauri.conf.json").read_text())
    generate(
        Path("release-artifacts"), Path("release-out"), version=os.environ["VERSION"], repo=os.environ["REPO"],
        release=os.environ["RELEASE"] == "true", endpoints=config["plugins"]["updater"]["endpoints"],
    )
