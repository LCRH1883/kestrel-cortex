"""The Gemini adapter, through the real ``google-genai`` package, against a stand-in for Google on this computer."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import gemini, model_catalog, providers
from caseorg_core.ai.tests import ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent

pytest.importorskip("google.genai", reason="google-genai is not in this image yet; it needs a rebuild")
pytestmark = pytest.mark.django_db
KEY = "synthetic-not-a-key"


def says(*parts, finish="STOP", **extra):
    return 200, {"candidates": [{"content": {"role": "model", "parts": list(parts)}, "finishReason": finish}], **extra}


def fails(code, status, message="", reason=None):
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}] if reason else []
    return code, {"error": {"code": code, "status": status, "message": message, "details": details}}


class Google:
    """Answers with the queued replies and keeps what it was sent."""

    def __init__(self):
        self.replies, self.sent, self.paths, self.keys = [], [], [], []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.sent.append(body)
                outer.paths.append(self.path)
                outer.keys.append(self.headers.get("x-goog-api-key"))
                code, reply = outer.replies.pop(0)
                if code == "wait":
                    reply.wait(10)
                    return
                data = json.dumps(reply).encode()
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", "/elsewhere")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(gemini, "BASE_URL", fake.url)
    monkeypatch.setenv("GEMINI_TEST_KEY", KEY)
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def _profile(**kwargs):
    values = {"name": "Gemini", "kind": AiProfile.Kind.GEMINI, "model_id": "gemini-helium",
              "api_key_env": "GEMINI_TEST_KEY"} | kwargs
    return AiProfile(**values)


def _complete(**kwargs):
    return gemini.GeminiAdapter().complete(_profile(), "Be brief.", "Hello", max_tokens=200, **kwargs)


def test_a_plain_request(google):
    google.replies = [says({"text": "secret thinking", "thought": True}, {"text": "Good "}, {"text": "day."})]
    assert _complete() == "Good day."
    assert google.paths == ["/v1beta/models/gemini-helium:generateContent"] and google.keys == [KEY]
    sent = google.sent[0]
    assert sent["systemInstruction"]["parts"][0]["text"] == "Be brief."
    assert sent["generationConfig"] == {"maxOutputTokens": 16000}  # room for the thinking, which Google counts too


def test_structured_output(google):
    schema = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}
    google.replies = [says({"text": '{"n": 3}'})]
    assert json.loads(_complete(json_schema=schema)) == {"n": 3}
    config = google.sent[0]["generationConfig"]
    assert config["responseMimeType"] == "application/json" and config["responseJsonSchema"] == schema


def test_settings_from_the_environment_cannot_send_a_request_elsewhere(google, monkeypatch):
    for name, value in {"GOOGLE_GEMINI_BASE_URL": "http://127.0.0.1:9/", "GOOGLE_GENAI_USE_VERTEXAI": "true",
                        "GOOGLE_GENAI_USE_ENTERPRISE": "true", "GOOGLE_API_KEY": "another-key",
                        "GOOGLE_GENAI_API_VERSION": "v9", "GOOGLE_CLOUD_PROJECT": "another"}.items():
        monkeypatch.setenv(name, value)
    google.replies = [says({"text": "ok"})]
    assert _complete() == "ok"
    assert google.keys == [KEY] and google.paths[0].startswith("/v1beta/models/")


def test_a_redirect_is_not_followed(google):
    google.replies = [(302, {}), says({"text": "wrong"})]
    with pytest.raises(providers.ProviderError):
        _complete()
    assert len(google.sent) == 1


@pytest.mark.parametrize("reply, words, status", [
    (fails(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.", "API_KEY_INVALID"),
     "did not accept the Gemini API key", "auth_error"),
    (fails(403, "PERMISSION_DENIED", "Your API key was reported as leaked."), "did not accept", "auth_error"),
    (fails(403, "PERMISSION_DENIED", "Billing is off."), "Billing is off", "auth_error"),
    (fails(429, "RESOURCE_EXHAUSTED", "Quota exceeded"), "quota", "provider_error"),
    (fails(404, "NOT_FOUND", "no such model"), "no Gemini model named 'gemini-helium'", "provider_error"),
    (fails(503, "UNAVAILABLE", "overloaded"), "not available right now", "provider_error"),
    (fails(400, "INVALID_ARGUMENT", "Bad schema"), "Bad schema", "provider_error"),
    ((200, {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}), "blocked .*prohibited content", "provider_error"),
    (says(finish="SAFETY"), "blocked .*safety", "provider_error"),
    (says({"text": "half an ans"}, finish="MAX_TOKENS"), "reading or reply limit", "provider_error"),
    (says({"text": "x"}, finish="MALFORMED_FUNCTION_CALL"), "did not complete", "provider_error"),
    ((200, {}), "did not complete", "provider_error"),
])
def test_errors_are_plain_and_never_hold_the_key(google, reply, words, status):
    google.replies = [reply]
    with pytest.raises(providers.ProviderError, match=words) as caught:
        _complete()
    assert caught.value.status_code == status and KEY not in str(caught.value)
    assert len(google.sent) == 1  # not sent again by itself


def test_no_network_and_no_answer_in_time(google, monkeypatch):
    hold = threading.Event()
    google.replies = [("wait", hold)]
    with pytest.raises(providers.ProviderError, match="did not answer in time"):
        _complete(timeout=0.4)
    hold.set()
    monkeypatch.setattr(gemini, "BASE_URL", "http://127.0.0.1:9/")
    with pytest.raises(providers.ProviderError, match="Check the internet connection"):
        _complete()


def test_effort_becomes_a_level_the_model_has(google):
    level = model_catalog.gemini_thinking_level
    assert level("gemini-helium", "max") == "XHIGH" and level("gemini-4-neon", "xhigh") == "XHIGH"
    assert level("gemini-4-carbon", "max") == "HIGH" and level("gemini-3.8-flash", "low") == "LOW"
    assert level("gemini-2.5-flash-lite", "high") == "" and level("gemini-helium", "") == ""
    google.replies = [says({"text": "ok"})]
    gemini.GeminiAdapter().complete(_profile(reasoning_effort="low"), "s", "p", max_tokens=50000)
    assert google.sent[0]["generationConfig"] == {"maxOutputTokens": 50000, "thinkingConfig": {"thinking_level": "LOW"}}


def test_a_question_with_a_tool_call_leaves_out_privileged_text_and_is_recorded(google, ai_world):  # noqa: F811
    client = ai_world["client"]
    made = client.post("/api/ai/profiles", {"name": "Gemini", "kind": "gemini", "model_id": "gemini-helium",
                                            "destination": "local_ai", "api_key_env": "GEMINI_TEST_KEY"}, format="json")
    assert made.status_code == 201, made.content
    assert made.json()["destination"] == "hosted_ai"  # never treated as local, whatever was asked
    assert made.json()["models"][0] == "gemini-helium" and KEY not in made.content.decode()
    probe = client.post(f"/api/ai/profiles/{made.json()['id']}/probe").json()
    assert probe["ok"] is True and google.sent == []

    call = {"functionCall": {"id": "c1", "name": "search_case", "args": {"query": "approval request"}},
            "thoughtSignature": "c2lnbmVk"}
    refused = {"functionCall": {"id": "c2", "name": "open_passage",
                                "args": {"label": "EV-9502", "version": 1, "page": 1}}}
    google.replies = [says(call, refused), says({"text": "The approval request remains pending [EV-9501 v1 p.1]."})]
    asked = client.post("/api/proceedings/C1/ai/questions", {
        "question": "What does the case say about approval and counsel settling?", "profile_id": made.json()["id"],
    }, format="json").json()
    providers.run_question_task(asked["id"])
    body = client.get(f"/api/proceedings/C1/ai/questions/{asked['id']}").json()
    assert body["status"] == "ok", body
    assert any(c["label"] == "EV-9501" for c in body["citations"])

    first, second = google.sent
    names = [f["name"] for f in first["tools"][0]["functionDeclarations"]]
    assert "search_case" in names
    asked_again, results = second["contents"][1:]
    assert asked_again["parts"][0]["thoughtSignature"] == "c2lnbmVk"
    assert [p["functionResponse"]["id"] for p in results["parts"]] == ["c1", "c2"]
    everything = json.dumps(google.sent)
    assert "approval request" in everything and "CONFIDENTIAL ATTORNEY-CLIENT ADVICE" not in everything

    event = AuditEvent.objects.get(action=actions.AI_QUESTION)
    assert (event.detail["provider"], event.detail["model"], event.detail["hosted"]) == ("gemini", "gemini-helium", True)
    assert KEY not in str(event.detail)


def test_a_missing_key_is_said_before_anything_is_sent(google, ai_world, monkeypatch):  # noqa: F811
    monkeypatch.delenv("GEMINI_TEST_KEY")
    profile = _profile()
    profile.save()
    asked = ai_world["client"].post("/api/proceedings/C1/ai/questions", {"question": "Hi?", "profile_id": profile.id},
                                    format="json").json()
    assert asked["status"] == "auth_error" and "GEMINI_TEST_KEY" in asked["error_detail"] and google.sent == []
    assert providers.key_name(_profile(api_key_env="")) == "GEMINI_API_KEY"


def test_tools_outside_the_allowed_list_are_neither_offered_nor_run(google, ai_world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(providers.tool_service, "dispatch_tool", lambda *a, **k: pytest.fail("the tool was run"))
    google.replies = [says({"functionCall": {"name": "search_case", "args": {}}})] * providers.MAX_TOOL_ROUNDS
    with pytest.raises(providers.ProviderError, match="maximum tool-calling rounds"):
        gemini.GeminiAdapter().answer(_profile(), user=ai_world["user"], proceeding=ai_world["C1"], question="q",
                                      passages=[], run_id="r", allowed_tools=[])
    assert all("tools" not in sent for sent in google.sent)
    answer = google.sent[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]
    assert "not available" in answer["error"]
