import hashlib
from types import SimpleNamespace

import pytest

from .services import embedded
from .services import embedded_model as engine


def test_availability_checks_pinned_files_without_loading_weights(monkeypatch, tmp_path):
    monkeypatch.setattr(engine.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(embedded, "find_spec", lambda name: object())
    root = tmp_path / ".ollama" / "models"
    manifest = root / "manifests" / "registry.ollama.ai" / "library" / "qwen3.5" / "4b-q4_K_M"
    manifest.parent.mkdir(parents=True)
    model = root / "blobs" / f"sha256-{engine._MODEL_SHA}"
    model.parent.mkdir()
    assert not embedded.available()

    manifest.write_bytes(b"model manifest")
    monkeypatch.setattr(engine, "_MANIFEST_SHA", hashlib.sha256(manifest.read_bytes()).hexdigest())
    model.write_bytes(b"GGUF")
    monkeypatch.setattr(engine, "_MODEL_SIZE", 4)
    assert embedded.available()
    model.write_bytes(b"truncated GGUF size")
    assert not embedded.available()

    model.write_bytes(b"GGUF")
    manifest.write_bytes(b"unexpected manifest")
    assert not embedded.available()


def test_model_is_rejected_when_the_gguf_digest_differs(monkeypatch, tmp_path):
    path = tmp_path / "model"
    path.write_bytes(b"invalid GGUF")
    monkeypatch.setattr(engine, "_model", None)
    monkeypatch.setattr(engine, "_MODEL_SIZE", path.stat().st_size)
    monkeypatch.setattr(engine, "_model_location", lambda: (path, engine._fingerprint(path.stat())))
    with pytest.raises(embedded.EmbeddedInferenceError, match="integrity verification failed"):
        engine._load_model()


@pytest.mark.parametrize("finish_reason", ["stop", "length"])
def test_json_completion_is_bounded_and_resets_context(monkeypatch, finish_reason):
    observed = []
    messages = [{"role": "user", "content": "Synthetic request"}]

    def create_chat_completion(**kwargs):
        observed.append(kwargs)
        return {"choices": [{"finish_reason": finish_reason, "message": {"content": '{"answer": 42}'}}]}

    model = SimpleNamespace(create_chat_completion=create_chat_completion, reset=lambda: observed.append("reset"))
    monkeypatch.setattr(engine, "_load_model", lambda: model)
    if finish_reason == "stop":
        assert engine.complete(messages) == '{"answer": 42}'
    else:
        with pytest.raises(embedded.EmbeddedInferenceError, match="did not finish"):
            engine.complete(messages)
    assert observed == [
        {"messages": messages, "response_format": {"type": "json_object"},
         "max_tokens": engine._OUTPUT_TOKENS, "temperature": 0, "stream": False},
        "reset",
    ]


def test_multimodal_input_never_reaches_model(monkeypatch):
    monkeypatch.setattr(embedded._helper, "start", lambda: pytest.fail("helper started"))
    with pytest.raises(embedded.EmbeddedInferenceError, match="text-only"):
        embedded.complete([{"role": "user", "content": [{"type": "image_url"}]}])


def test_desktop_opt_in_is_shared_and_operator_disable_wins(settings, tmp_path, monkeypatch):
    from .services import local_settings
    from caseorg_core.search import embedded as search
    settings.DATA_DIR = tmp_path
    settings.CASEORG_MODE = "desktop"
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = ()
    monkeypatch.setattr(embedded, "available", lambda: True)
    monkeypatch.setattr(embedded, "verify", lambda: None)
    monkeypatch.setattr(search, "available", lambda: False)
    assert not local_settings.enabled("facts")
    local_settings.update("facts", True)
    assert local_settings.enabled("facts")
    with pytest.raises(ValueError):
        local_settings.update("search", True)
    with pytest.raises(ValueError):
        local_settings.update("../bad", True)
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"fact-extraction"}
    assert not local_settings.enabled("facts")
    local_settings.update("facts", False)
    settings.CASEORG_MODE = "server"
    with pytest.raises(ValueError):
        local_settings.update("facts", True)


@pytest.mark.parametrize("response", ['{"ready": true}', '{"ready": 1}', '{"ready": true, "extra": 0}', "not JSON"])
def test_synthetic_verification_checks_expected_response(monkeypatch, response):
    monkeypatch.setattr(embedded, "complete", lambda messages: response)
    if response == '{"ready": true}':
        embedded.verify()
    else:
        with pytest.raises(embedded.EmbeddedInferenceError, match="synthetic JSON check"):
            embedded.verify()


def test_failed_verification_does_not_persist_opt_in(settings, tmp_path, monkeypatch):
    from .services import local_settings

    settings.DATA_DIR = tmp_path
    settings.CASEORG_MODE = "desktop"
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = ()
    monkeypatch.setattr(embedded, "available", lambda: True)

    def fail():
        raise embedded.EmbeddedInferenceError("failed")
    monkeypatch.setattr(embedded, "verify", fail)
    with pytest.raises(ValueError, match="synthetic readiness"):
        local_settings.update("facts", True)
    assert not local_settings.enabled("facts")


def test_loader_reads_the_verified_descriptor(monkeypatch, tmp_path):
    import sys

    path = tmp_path / "synthetic.gguf"
    payload = b"GGUF synthetic fixture"
    path.write_bytes(payload)
    monkeypatch.setattr(engine, "_MODEL_SIZE", len(payload))
    monkeypatch.setattr(engine, "_MODEL_SHA", hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(engine, "_model", None)
    monkeypatch.setattr(engine, "_model_identity", None)
    monkeypatch.setattr(engine, "_model_location", lambda: (path, engine._fingerprint(path.stat())))
    template = "synthetic template"
    model = SimpleNamespace(close=lambda: None, metadata={"tokenizer.chat_template": template})
    prompts = []

    class Formatter:
        def __init__(self, source, *, eos_token, bos_token):
            assert source == template and eos_token == "<|im_end|>"

        def to_chat_handler(self):
            return lambda **kwargs: prompts.append(kwargs)

    def load(*, model_path, use_mmap, n_gpu_layers, **kwargs):
        assert model_path.startswith("/dev/fd/")
        assert engine.Path(model_path).read_bytes() == payload
        assert use_mmap is False and n_gpu_layers == 0
        return model

    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=load, llama_supports_gpu_offload=lambda: False))
    monkeypatch.setitem(sys.modules, "llama_cpp.llama_chat_format", SimpleNamespace(Jinja2ChatFormatter=Formatter))
    assert engine._load_model() is model
    assert engine._load_model() is model
    model.chat_handler(messages=[])
    assert prompts == [{"messages": [], "enable_thinking": False}]  # Thinking stays off for JSON answers.


def test_offline_pilot_constrains_output_without_inserting_source_text(monkeypatch):
    schema = {"type": "object", "properties": {"quote": {"type": "string"}}}
    calls = []

    def complete(**kwargs):
        calls.append(kwargs["response_format"])
        return {"choices": [{"finish_reason": "stop", "message": {"content": '{"quote":"Synthetic"}'}}]}

    model = SimpleNamespace(create_chat_completion=complete, reset=lambda: None)
    monkeypatch.setattr(engine, "_load_model", lambda: model)
    assert engine.complete([{"role": "user", "content": "Synthetic"}], schema=schema) == '{"quote":"Synthetic"}'
    assert calls == [{"type": "json_object", "schema": schema}]


class FakeLlama:
    """One token per word. Records what was read and what was restored."""

    metadata = {"tokenizer.chat_template": ""}
    ctx = "context"

    def __init__(self):
        self.words, self.read, self.n_tokens = {}, [], 0

    def tokenize(self, text, **options):
        return [self.words.setdefault(word, len(self.words)) for word in text.decode().split()]

    def eval(self, tokens):
        self.read.append((self.n_tokens, len(tokens)))
        self.n_tokens += len(tokens)

    def reset(self):
        self.n_tokens = 0

    def n_vocab(self):
        return 100


@pytest.fixture
def fake_llama(monkeypatch):
    import ctypes
    import sys

    model, scores = FakeLlama(), (ctypes.c_float * 100)()
    runtime = SimpleNamespace(
        llama_get_logits=lambda ctx: ctypes.cast(scores, ctypes.POINTER(ctypes.c_float)),
        llama_state_get_size=lambda ctx: 8,
        llama_state_get_data=lambda ctx, buffer, size: 4,
        llama_state_set_data=lambda ctx, buffer, size: size,
    )

    def formatter(template, **options):
        return lambda messages, **options: SimpleNamespace(
            prompt=" ".join(f"{message['role']} {message['content']}" for message in messages) + " answer:")

    monkeypatch.setitem(sys.modules, "llama_cpp", runtime)
    monkeypatch.setitem(sys.modules, "llama_cpp.llama_chat_format", SimpleNamespace(Jinja2ChatFormatter=formatter))
    monkeypatch.setattr(engine, "_load_model", lambda: model)
    monkeypatch.setattr(engine, "_starts", {})
    model.scores = scores
    return model


def _examples(last, first="rule"):
    return [{"role": "system", "content": first}, {"role": "user", "content": "one"},
            {"role": "assistant", "content": "Y"}, {"role": "user", "content": last}]


def test_answer_likelihoods_are_read_without_generating(fake_llama):
    fake_llama.scores[fake_llama.tokenize(b"Y")[0]] = 5.0
    likely = engine.choose([{"role": "user", "content": "Is it so?"}], ("Y", "N"))
    assert likely["Y"] - likely["N"] == pytest.approx(5.0) and likely["Y"] < 0
    assert fake_llama.n_tokens == 0 and not engine._starts


def test_worked_examples_are_read_once_and_only_four_sets_are_kept(fake_llama):
    engine.choose(_examples("first pair"), ("Y", "N"))
    engine.choose(_examples("second pair"), ("Y", "N"))
    (start, long), (_, rest), again = fake_llama.read
    assert start == 0 and again == (long, rest)
    for name in "bcdef":
        engine.choose(_examples("first pair", name), ("Y", "N"))
    assert len(engine._starts) == 4


def test_an_answer_must_be_one_token(fake_llama):
    for answers in ((), ("two words",)):
        with pytest.raises(embedded.EmbeddedInferenceError, match="single token"):
            engine.choose(_examples("pair"), answers)


class WritingLlama(FakeLlama):
    """Continues with the prepared words, one per step, and then ends."""

    def __init__(self, scores, *written):
        super().__init__()
        self.scores, self.written, self.steps = scores, list(written), 0
        self.end = self.tokenize(b"<end>")[0]

    def token_eos(self):
        return self.end

    def detokenize(self, tokens):
        names = {token: word for word, token in self.words.items()}
        return " ".join(names[token] for token in tokens).encode()

    def eval(self, tokens):
        super().eval(tokens)
        for index in range(self.n_vocab()):
            self.scores[index] = 0.0
        self.scores[self.tokenize((self.written[self.steps] if self.steps < len(self.written) else "<end>").encode())[0]] = 9.0
        self.steps += 1


@pytest.fixture
def writing_llama(fake_llama, monkeypatch):
    def prepare(*written):
        model = WritingLlama(fake_llama.scores, *written)
        monkeypatch.setattr(engine, "_load_model", lambda: model)
        return model

    return prepare


def test_the_model_writes_up_to_the_answer_and_the_answer_is_read_off(writing_llama):
    model = writing_llama("Gap:", "none", "Answer:", "Y")
    text, likely = engine.write_then_choose([{"role": "user", "content": "Is it so?"}], ("Y", "N"), until="Answer:")
    assert text == "Gap: none Answer:"
    assert set(likely) == {"Y", "N"} and likely["Y"] - likely["N"] == pytest.approx(9.0)
    assert model.n_tokens == 0


@pytest.mark.parametrize("written", [("Gap:", "none"), ("on",) * 500])
def test_no_answer_is_likely_when_the_model_does_not_reach_it(writing_llama, written):
    model = writing_llama(*written)
    _, likely = engine.write_then_choose([{"role": "user", "content": "Is it so?"}], ("Y", "N"), until="Answer:")
    assert likely == {} and model.steps <= engine._NOTE_TOKENS + 1
