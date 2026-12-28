"""Build the opt-in, sandboxed macOS Vision helper in a new local development directory."""

import hashlib
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path


def stage(destination):
    if destination.suffix != ".app" or destination.exists():
        raise SystemExit("Choose an unused .app path outside the evidence vault.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        app = Path(directory) / "VisionOCR.app"
        binary = app / "Contents/MacOS/VisionOCR"
        binary.parent.mkdir(parents=True)
        info = {"CFBundleIdentifier": "io.kestrel.cortex.visionocr", "CFBundleExecutable": binary.name,
                "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "LSBackgroundOnly": True}
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        entitlements = Path(directory) / "sandbox.plist"
        entitlements.write_bytes(plistlib.dumps({"com.apple.security.app-sandbox": True}))
        subprocess.run(["/usr/bin/swiftc", "-O", Path(__file__).with_name("VisionOCR.swift"), "-o", binary], check=True)
        subprocess.run(["/usr/bin/codesign", "--sign", "-", "--force", "--entitlements", entitlements, app], check=True)
        checksum = hashlib.sha256(binary.read_bytes()).hexdigest()
        app.rename(destination)
    print(f"CASEORG_PDF_VISION_SHA256={checksum}")


if __name__ == "__main__":
    stage(Path(sys.argv[1]).resolve())
