"""Build the SSH command from local administrator settings only."""

from pathlib import Path
import re


def remote_command(config):
    host = config["host"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host):
        raise ValueError("Invalid NAS host name.")
    ssh = [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=20",
    ]
    if config.get("identity"):
        ssh += [
            "-o",
            "IdentitiesOnly=yes",
            "-i",
            str(Path(config["identity"]).expanduser()),
        ]
    ssh.append("root@" + host)
    cfg = config.get("config_dir", "")
    if not re.fullmatch(
        r"/mnt/(?:[a-zA-Z0-9][a-zA-Z0-9._-]*/)*[a-zA-Z0-9][a-zA-Z0-9._-]*", cfg
    ):
        raise ValueError("Invalid TrueNAS configuration directory.")
    return [*ssh, f"CORTEX_CONFIG_DIR={cfg}"]
