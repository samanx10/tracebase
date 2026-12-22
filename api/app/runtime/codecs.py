"""Checkpoint codecs for providers' own message objects (AssistantMessage.provider_content).

Each provider owns how its content is stored: its adapter module registers a codec
for its `kind`. A checkpoint records `{"kind": ..., "content": ...}`. Decoding a
kind whose module isn't loaded yet imports that module (LAZY), so this file and
checkpoint.py import no provider SDK, and a fresh worker can still resume a run.

Providers whose content is plain JSON (Anthropic content blocks) wrap it in
ProviderContent; Gemini keeps the SDK's `types.Content`, which carries bytes.
"""

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProviderContent:
    """JSON-native provider content, tagged with the provider that produced it."""

    provider: str
    data: Any


@dataclass(frozen=True)
class Codec:
    handles: Callable[[Any], bool]
    encode: Callable[[Any], Any]
    decode: Callable[[Any], Any]


_CODECS: dict[str, Codec] = {}
# Kinds that may sit in old checkpoints, and the module that registers each codec.
LAZY: dict[str, str] = {
    "gemini": "app.runtime.gemini_model",
    "anthropic": "app.runtime.anthropic_model",
}


def register(kind: str, codec: Codec) -> None:
    _CODECS[kind] = codec


def json_codec(kind: str) -> Codec:
    """The codec for a provider whose content is ProviderContent(kind, JSON)."""
    return Codec(
        handles=lambda c: isinstance(c, ProviderContent) and c.provider == kind,
        encode=lambda c: c.data,
        decode=lambda d: ProviderContent(kind, d),
    )


def _codec(kind: str) -> Codec | None:
    if kind not in _CODECS and kind in LAZY:
        importlib.import_module(LAZY[kind])
    return _CODECS.get(kind)


def encode(content: Any) -> dict[str, Any] | None:
    if content is None:
        return None
    for kind, codec in _CODECS.items():
        if codec.handles(content):
            return {"kind": kind, "content": codec.encode(content)}
    if isinstance(content, ProviderContent) and (codec := _codec(content.provider)):
        return {"kind": content.provider, "content": codec.encode(content)}
    raise TypeError(f"can't checkpoint provider content of type {type(content).__name__}")


def decode(data: dict[str, Any] | None) -> Any:
    if data is None:
        return None
    codec = _codec(data["kind"])
    if codec is None:
        raise ValueError(f"unknown provider content kind {data['kind']!r}")
    return codec.decode(data["content"])
