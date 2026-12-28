"""The built-in language model itself. Runs only in a helper process (``platform.model_helper``), never in the app's own.

Loaded there by its path, so it may use the standard library and the model's runtime and nothing of the app.
"""

import hashlib
import json
import os
import stat
from functools import partial
from pathlib import Path

_MANIFEST_SHA = "0bfd9b30a103a15f8293afaf1846a5073890afad5248553f3ea978626372c586"
_MODEL_SHA = "a9d0a3e1d8c91732a3812becd31f8d4a8ff57414903f226306069f0437e2ac50"
_MODEL_SIZE = 2_648_593_216
_TAG = "4b-q4_K_M"  # The GGUF build. The plain 4b tag on a Mac can be the MLX build, which this runtime cannot read.
MODEL_ID = f"qwen3.5:{_TAG}@{_MANIFEST_SHA}"
_CONTEXT_TOKENS = 8192
_OUTPUT_TOKENS = 1600
_NOTE_TOKENS = 340  # for the short lines a model writes before it answers
NOT_THERE = "The pinned embedded model is unavailable."
IDLE_S, QUIET_S, TURN_S = 120, 2, 30  # loading takes about 3 seconds
_KEPT_STARTS = 4  # one question may use four sets of worked examples
_model = None
_model_identity = None
_starts = {}  # The model's state after the worked examples of a question, so that they are read once, not for every pair.


class EmbeddedInferenceError(RuntimeError):
    """The embedded model is unavailable or could not complete the request."""


def _fingerprint(info):
    if not stat.S_ISREG(info.st_mode) or info.st_size != _MODEL_SIZE:
        raise EmbeddedInferenceError(NOT_THERE)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _files() -> tuple[Path, Path]:
    root = Path.home() / ".ollama" / "models"
    return (root / "manifests" / "registry.ollama.ai" / "library" / "qwen3.5" / _TAG, root / "blobs" / f"sha256-{_MODEL_SHA}")


def _model_location():
    if os.name != "posix":
        return None
    manifest, model = _files()
    try:
        with manifest.open("rb") as file:
            if hashlib.sha256(file.read(4096)).hexdigest() != _MANIFEST_SHA:
                return None
        return model, _fingerprint(model.lstat())
    except (OSError, EmbeddedInferenceError):
        return None


def _answer_directly(model):
    """Qwen starts by thinking unless told not to. A forced JSON answer cuts that off and makes the answer worse."""
    from llama_cpp.llama_chat_format import Jinja2ChatFormatter

    formatter = Jinja2ChatFormatter(model.metadata["tokenizer.chat_template"], eos_token="<|im_end|>", bos_token="")
    model.chat_handler = partial(formatter.to_chat_handler(), enable_thinking=False)


def _load_model():
    global _model, _model_identity
    location = _model_location()
    if location is None:
        raise EmbeddedInferenceError(NOT_THERE)
    path, identity = location
    if _model is None or _model_identity != identity:
        _close()
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as blob:
            before = _fingerprint(os.fstat(blob.fileno()))
            digest = hashlib.file_digest(blob, "sha256").hexdigest()
            if before != identity or digest != _MODEL_SHA or _fingerprint(os.fstat(blob.fileno())) != before:
                raise EmbeddedInferenceError("Embedded model integrity verification failed.")
            from llama_cpp import Llama, llama_supports_gpu_offload

            blob.seek(0)
            model = Llama(model_path=f"/dev/fd/{blob.fileno()}", use_mmap=False, n_ctx=_CONTEXT_TOKENS,
                          n_gpu_layers=-1 if llama_supports_gpu_offload() else 0, seed=19, verbose=False)
            if _fingerprint(os.fstat(blob.fileno())) != before or _model_location() != location:
                model.close()
                raise EmbeddedInferenceError("Embedded model changed during loading.")
            try:
                _answer_directly(model)
            except BaseException:
                model.close()
                raise
        _model, _model_identity = model, identity
    return _model


def _text_only(messages):
    chat = [{"role": message["role"], "content": message["content"]} for message in messages]
    if not chat or any(
        message["role"] not in ("user", "system", "assistant")
        or not isinstance(message["content"], str) for message in chat
    ):
        raise EmbeddedInferenceError("Embedded inference requires text-only chat messages.")
    return chat


def _tokens(model, chat):
    from llama_cpp.llama_chat_format import Jinja2ChatFormatter

    formatter = Jinja2ChatFormatter(model.metadata["tokenizer.chat_template"], eos_token="<|im_end|>", bos_token="")
    return model.tokenize(formatter(messages=chat, enable_thinking=False).prompt.encode(), add_bos=False, special=True)


def _read_prompt(model, chat):
    """Run the prompt through the model. The part before the last message is kept for the next call."""
    import ctypes

    import llama_cpp

    tokens = _tokens(model, chat)
    start = 0
    if len(chat) > 2:
        other = _tokens(model, [*chat[:-1], {"role": "user", "content": "\N{SNOWMAN}"}])
        start = next((i for i, pair in enumerate(zip(tokens, other, strict=False)) if pair[0] != pair[1]), 0)
    model.reset()
    if start:
        key = tuple(tokens[:start])
        kept = _starts.pop(key, None)
        if kept is None:
            model.eval(tokens[:start])
            buffer = (ctypes.c_uint8 * llama_cpp.llama_state_get_size(model.ctx))()
            kept = bytes(memoryview(buffer)[:llama_cpp.llama_state_get_data(model.ctx, buffer, len(buffer))])
        else:
            buffer = (ctypes.c_uint8 * len(kept)).from_buffer_copy(kept)
            if llama_cpp.llama_state_set_data(model.ctx, buffer, len(kept)) != len(kept):
                raise EmbeddedInferenceError("Embedded inference failed.")
            model.n_tokens = start
        _starts[key] = kept
        while len(_starts) > _KEPT_STARTS:
            del _starts[next(iter(_starts))]
    model.eval(tokens[start:])


def _answer_tokens(model, answers):
    tokens = {answer: model.tokenize(answer.encode(), add_bos=False) for answer in answers}
    if not tokens or any(len(found) != 1 for found in tokens.values()):
        raise EmbeddedInferenceError("Each answer must be a single token.")
    return {answer: found[0] for answer, found in tokens.items()}


def _next_scores(model):
    """The model's score for every token that could come next."""
    import llama_cpp
    import numpy

    return numpy.ctypeslib.as_array(llama_cpp.llama_get_logits(model.ctx), shape=(model.n_vocab(),)).astype(float)


def _likely(scores, tokens) -> dict[str, float]:
    import numpy

    total = numpy.logaddexp.reduce(scores)
    return {answer: float(scores[token] - total) for answer, token in tokens.items()}


def choose(messages, answers) -> dict[str, float]:
    try:
        chat = _text_only(messages)
        model = _load_model()
        tokens = _answer_tokens(model, answers)
        try:
            _read_prompt(model, chat)
            scores = _next_scores(model)
        finally:
            model.reset()
        return _likely(scores, tokens)
    except EmbeddedInferenceError:
        raise
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, IndexError, KeyError):
        raise EmbeddedInferenceError("Embedded inference failed.") from None


def write_then_choose(messages, answers, *, until: str) -> tuple[str, dict[str, float]]:
    try:
        chat = _text_only(messages)
        model = _load_model()
        tokens = _answer_tokens(model, [f" {answer}" for answer in answers])
        text, written, scores = "", [], None
        try:
            _read_prompt(model, chat)
            while len(written) < _NOTE_TOKENS:
                token = int(_next_scores(model).argmax())
                if token == model.token_eos():
                    break
                written.append(token)
                model.eval([token])
                text = model.detokenize(written).decode("utf-8", "ignore")
                if text.rstrip().endswith(until):
                    scores = _next_scores(model)
                    break
        finally:
            model.reset()
        likely = _likely(scores, tokens) if scores is not None else {}
        return text, {answer.strip(): value for answer, value in likely.items()}
    except EmbeddedInferenceError:
        raise
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, IndexError, KeyError):
        raise EmbeddedInferenceError("Embedded inference failed.") from None


def complete(messages, *, schema=None) -> str:
    try:
        chat = _text_only(messages)
        model = _load_model()
        try:
            result = model.create_chat_completion(
                messages=chat,
                response_format={"type": "json_object", **({"schema": schema} if schema else {})},
                max_tokens=_OUTPUT_TOKENS, temperature=0, stream=False,
            )
        finally:
            model.reset()
        choice = result["choices"][0]
        content = choice["message"]["content"]
        if choice["finish_reason"] != "stop" or not isinstance(content, str) or not content.strip():
            raise EmbeddedInferenceError("The embedded model did not finish a JSON response.")
        return content
    except EmbeddedInferenceError:
        raise
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, IndexError, KeyError):
        raise EmbeddedInferenceError("Embedded inference failed.") from None


def _close():
    global _model
    _starts.clear()
    if _model is not None:
        model, _model = _model, None
        model.close()


# ------------------------------------------------------------------ for the helper process

Unavailable = EmbeddedInferenceError


def files() -> tuple[Path, Path]:
    return _files()


def loaded() -> bool:
    return _model is not None


def replaced() -> bool:
    return _model_identity is not None and (_model_location() or (None, None))[1] != _model_identity


def answer(question: dict):
    ask, messages = question["ask"], question["messages"]
    if ask == "choose":
        return choose(messages, question["answers"])
    if ask == "write_then_choose":
        return write_then_choose(messages, question["answers"], until=question["until"])
    return complete(messages, schema=question["schema"])
