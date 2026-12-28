"""The real Node.js and Gemini CLI, installed by the app's installer and run in the real sandbox. Not run by default:

    CORTEX_CHECK_GEMINI_CLI=1 pytest core/caseorg_core/ai/test_gemini_cli_real.py

It downloads about 90 MB from nodejs.org and the npm registry. Google's service is played by a server on this
computer, which is also the program's proxy: an attempt to reach any other address is recorded and refused.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from caseorg_core.ai.models import AgentRun
from caseorg_core.ai.services import agent_installer, agent_launch, agent_runner, gemini_cli
from caseorg_core.cases.models import Proceeding

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(os.environ.get("CORTEX_CHECK_GEMINI_CLI") != "1", reason="downloads the real programs"),
]


class Google(BaseHTTPRequestHandler):
    sent, elsewhere, refuse = [], [], False

    def log_message(self, *args):
        pass

    def do_CONNECT(self):
        self.elsewhere.append(self.path)
        self.send_error(403)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.sent.append(body)
        if self.refuse:
            data = json.dumps({"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT"}})
            return self._send(400, "application/json", data)
        parts = [part for content in body["contents"] for part in content["parts"]]
        done = [part["functionResponse"] for part in parts if "functionResponse" in part]
        part = {"text": "All done."} if done else {
            "functionCall": {"name": "mcp_cortex_search_case", "args": {"query": "synthetic"}}, "thoughtSignature": "c2ln"}
        reply = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}]}
        self._send(200, "text/event-stream", f"data: {json.dumps(reply)}\r\n\r\n")

    def _send(self, code, kind, text):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())


def test_install_and_run(tmp_path, settings, live_server, django_user_model, monkeypatch):
    for name in ("vault", "agent-data"):
        (tmp_path / name).mkdir(exist_ok=True)
    settings.VAULT_DIR, settings.AGENT_DATA_DIR = tmp_path / "vault", tmp_path / "agent-data"
    settings.BACKUP_DIR = tmp_path / "backups"
    assert agent_launch.enforcement("gemini", file_tools=False).enforced_by == "os-sandbox"

    assert agent_installer.install_managed_sync("gemini")["version"] == gemini_cli.VERSION
    program, version = agent_installer.detect_managed_binary("gemini")
    assert version == gemini_cli.VERSION

    server = ThreadingHTTPServer(("127.0.0.1", 0), Google)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"http://127.0.0.1:{server.server_port}"
    starter = program.with_name("check")
    starter.write_text(f"#!/bin/sh\nexport GOOGLE_GEMINI_BASE_URL={here} HTTPS_PROXY={here} https_proxy={here} "
                       f"NO_PROXY=127.0.0.1,localhost\nexec {program} \"$@\"\n")
    starter.chmod(0o755)
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-not-a-key")
    user = django_user_model.objects.create_user(username="real", is_staff=True)
    case = Proceeding.objects.create(code="REAL", label="Synthetic", is_synthetic=True)

    def run():
        made = AgentRun.objects.create(run_id=f"run-{AgentRun.objects.count()}", proceeding=case, user=user,
                                       agent_id="gemini", prompt="Find it", model_id="gemini-helium", timeout_s=90)
        agent_runner.run_agent_task(made.pk, binary_override=str(starter), mcp_url_override=f"{live_server.url}/mcp")
        made.refresh_from_db()
        return made, [(e.kind, e.summary) for e in made.events.all()]

    done, events = run()
    assert (done.status, done.final_answer, done.enforced_by) == ("completed", "All done.", "os-sandbox"), (
        done.error_detail, events)
    offered = [f["name"] for tool in Google.sent[0]["tools"] for f in tool["functionDeclarations"]]
    assert offered and all(name.startswith("mcp_cortex_") for name in offered), offered
    result = next(p["functionResponse"] for c in Google.sent[-1]["contents"] for p in c["parts"] if "functionResponse" in p)
    assert "error" not in result["response"], result

    Google.refuse = True
    refused, _events = run()
    assert (refused.status, refused.error_detail) == ("failed", "API key not valid.")
    assert Google.elsewhere == []
    assert not list((tmp_path / "agent-data/tmp").iterdir())
    server.shutdown()
