"""Stand-ins for the IMAP and Microsoft Graph servers, shared by the mail account tests."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

SHARED_MAILBOX = "shared-team@example.invalid"
SHARED_GRAPH = "/".join(("https://graph.microsoft.com/v1.0", "users", "shared-team%40example.invalid", ""))


def _fake_address(name: bytes, mailbox: bytes, host: bytes):
    return SimpleNamespace(name=name, route=None, mailbox=mailbox, host=host)


def _fake_envelope(subject: bytes, from_addr, to_addr, dt: datetime, message_id: bytes):
    return SimpleNamespace(
        subject=subject,
        from_=[from_addr],
        to=[to_addr],
        cc=[],
        date=dt,
        message_id=message_id,
    )


class FakeIMAPClient:
    """In-memory mock of imapclient.IMAPClient enforcing read-only usage."""

    WRITE_METHODS = (
        "add_flags",
        "set_flags",
        "remove_flags",
        "delete_messages",
        "move",
        "copy",
        "append",
        "expunge",
        "create_folder",
        "delete_folder",
    )

    def __init__(
        self,
        messages: dict[int, dict],
        *,
        uidvalidity: int = 9001,
        folders: list[tuple] | None = None,
        namespaces: tuple | None = None,
        capabilities: tuple[bytes, ...] = (),
    ):
        self.messages = messages
        self.uidvalidity = uidvalidity
        self.folders = folders or [
            ((b"\\HasNoChildren",), b"/", "INBOX"),
            ((b"\\HasNoChildren",), b"/", "Shared/CaseA"),
            ((b"\\HasNoChildren",), b"/", "Archive"),
        ]
        self.namespaces = namespaces or ((("", "/"),), (), (("Shared/", "/"),))
        self.capabilities = {c.upper() for c in capabilities}
        self.calls: list[tuple] = []
        self.logged_out = False

    def has_capability(self, cap):
        key = cap.upper() if isinstance(cap, bytes) else str(cap).encode("ascii").upper()
        return key in self.capabilities

    def login(self, username, password):
        self.calls.append(("login", username))
        return b"OK"

    def namespace(self):
        self.calls.append(("namespace",))
        return self.namespaces

    def list_folders(self):
        self.calls.append(("list_folders",))
        return list(self.folders)

    def select_folder(self, folder, readonly=False):
        self.calls.append(("select_folder", folder, readonly))
        assert readonly is True, "IMAP connector MUST always open folders with readonly=True"
        return {b"UIDVALIDITY": self.uidvalidity, b"EXISTS": len(self.messages)}

    def search(self, criteria):
        self.calls.append(("search", list(criteria)))
        return sorted(self.messages.keys())

    def fetch(self, uids, parts):
        parts_list = list(parts)
        self.calls.append(("fetch", list(uids), parts_list))
        for p in parts_list:
            up = str(p).upper()
            assert up != "RFC822", "Must never fetch RFC822 (sets \\Seen)"
            assert up != "BODY[]", "Must use BODY.PEEK[] instead of BODY[]"
        out = {}
        for uid in uids:
            if uid in self.messages:
                row = dict(self.messages[uid])
                result = {}
                for p in parts_list:
                    up = str(p).upper()
                    if up == "ENVELOPE":
                        result[b"ENVELOPE"] = row["envelope"]
                    elif up == "RFC822.SIZE":
                        result[b"RFC822.SIZE"] = len(row["raw"])
                    elif up == "BODYSTRUCTURE":
                        result[b"BODYSTRUCTURE"] = row["bodystructure"]
                    elif up == "FLAGS":
                        result[b"FLAGS"] = tuple(row.get("flags", ()))
                        if "gm_labels" in row:
                            result[b"X-GM-LABELS"] = tuple(row["gm_labels"])
                    elif up == "BODY.PEEK[]":
                        result[b"BODY[]"] = row["raw"]
                out[uid] = result
        return out

    def logout(self):
        self.logged_out = True
        return b"BYE"

    def __getattr__(self, name):
        if name in self.WRITE_METHODS:
            raise AssertionError(f"Read-only IMAP connector must never call {name}()")
        raise AttributeError(name)


class FakeHTTPResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
