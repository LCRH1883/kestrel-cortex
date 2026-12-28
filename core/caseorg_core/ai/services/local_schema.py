"""Response formats for the local Qwen preset. Callers still validate each answer."""

import re

from ..models import AiProfile

TEXT = {"type": "string"}
NUMBER = {"type": "integer"}


# Quantised (GGUF) Qwen 3.5 builds accept a response format. The MLX build behind the plain tag on a Mac does not.
_PRESET = re.compile(r"qwen3\.5:[\w.]+-q\d\w*", re.I)


def enabled(profile):
    return profile.kind == AiProfile.Kind.LOCAL_OLLAMA and bool(_PRESET.fullmatch(profile.model_id))


def fields(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def array(item, maximum):
    return {"type": "array", "items": item, "maxItems": maximum}


def choice(values):
    return {"enum": list(values)}
