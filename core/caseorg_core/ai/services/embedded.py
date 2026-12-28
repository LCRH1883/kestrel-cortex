"""Offline JSON completions using an already installed, pinned GGUF model.

The model (``embedded_model``) runs in a helper process of its own, started when it is first asked something. How that
works, and why: ``platform.model_helper``.
"""

import atexit
import json
from importlib.util import find_spec
from pathlib import Path

from caseorg_core.platform.model_helper import Helper

from .embedded_model import MODEL_ID as MODEL_ID
from .embedded_model import EmbeddedInferenceError, _model_location, _text_only

_FAILED = "Embedded inference failed."
# One answer may take minutes on a computer without a graphics processor.
_helper = Helper(Path(__file__).with_name("embedded_model.py"), EmbeddedInferenceError, _FAILED, name="the built-in model",
                 wait_s=600, answer_s=600)
atexit.register(_helper.close)


def available() -> bool:
    """Check for the optional runtime and the local files without loading model weights."""
    return find_spec("llama_cpp") is not None and _model_location() is not None


def _ask(ask: str, messages, **more):
    try:
        chat = _text_only(messages)
    except EmbeddedInferenceError:
        raise
    except (ValueError, TypeError, KeyError):
        raise EmbeddedInferenceError(_FAILED) from None
    return _helper.ask({"ask": ask, "messages": chat, **more})


def choose(messages, answers) -> dict[str, float]:
    """How likely the model finds each one-token answer, as natural logarithms. Nothing is generated."""
    return _ask("choose", messages, answers=list(answers))


def write_then_choose(messages, answers, *, until: str) -> tuple[str, dict[str, float]]:
    """Let the model write a few short lines, then give how likely it finds each answer after the text ``until``.

    The worked examples in ``messages`` set the form of the lines. When the model does not reach ``until``, no answer is
    likely: the dictionary is empty. Slower than ``choose`` (seconds), so only for work in the background.
    """
    text, likely = _ask("write_then_choose", messages, answers=list(answers), until=until)
    return text, likely


def complete(messages, *, schema=None) -> str:
    """Generate JSON locally from text-only chat messages."""
    return _ask("complete", messages, schema=schema)


def verify() -> None:
    """Qualify the local runtime with a synthetic request before the user enables it."""
    text = complete([{"role": "user", "content": 'Return only a JSON object with one key "ready" whose value is true.'}])
    try:
        result = json.loads(text)
    except (ValueError, RecursionError):
        result = None
    if not isinstance(result, dict) or result.keys() != {"ready"} or result["ready"] is not True:
        raise EmbeddedInferenceError("The embedded facts model failed its synthetic JSON check.")
