"""Do the call documents fit in the context of a local model?

Ollama and LM Studio cut what does not fit without an error. This compares the size of the documents with the
context the server has loaded, which is often much smaller than the maximum the model supports. When only the
maximum is known, or the server does not answer, the context is unknown and there is nothing to say.

context_in_use() asks the server and can wait up to its timeout for each request: call it off the UI thread.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import urllib.request

from .providers import Provider

TIMEOUT = 2.0            # seconds for each request
CHARACTERS_A_TOKEN = 3   # English runs about 4; Italian and German less, so 3 counts too many rather than too few
RESERVED_TOKENS = 1000   # room for the question and the answer


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Only the address the person set is asked, not one it points to."""

    def redirect_request(self, *args, **kwargs):
        return None


def estimate_tokens(text: str) -> int:
    """About how many tokens the text takes, on the high side."""
    latin = sum(ord(c) < 0x250 for c in text)
    return math.ceil(latin / CHARACTERS_A_TOKEN) + len(text) - latin  # other scripts: up to a token a character


def documents_warning(text: str, context: int | None, server: str) -> str | None:
    """What to tell the person when the documents are too big, or None when they fit or the context is unknown."""
    if not text or not context:
        return None
    needed = estimate_tokens(text) + RESERVED_TOKENS
    if needed <= context:
        return None
    return (f"These documents don't fit: they need about {needed:,} tokens and {server} is set to {context:,}. "
            f"Raise the context length in {server} or remove some documents.")


def context_in_use(service: Provider, model: str, key: str | None = None, timeout: float = TIMEOUT) -> int | None:
    """The context length the server runs this model with, or None when it cannot be known.

    `service` is the provider at the address the person set (providers.with_address)."""
    ask = {"ollama": _ollama, "lm-studio": _lm_studio}.get(service.id)
    if ask is None or not service.base_url or not model:
        return None
    try:
        return ask(service.base_url.removesuffix("/v1"), model, key, timeout)
    except (OSError, ValueError, http.client.HTTPException, AttributeError, TypeError, KeyError):
        return None  # off, too slow, or an answer in another shape


def _ollama(root: str, model: str, key: str | None, timeout: float) -> int | None:
    wanted = _with_tag(model)
    for running in _json(f"{root}/api/ps", key, timeout)["models"]:
        if wanted in (_with_tag(running.get("name") or ""), _with_tag(running.get("model") or "")):
            return _positive(running.get("context_length"))
    # not loaded yet: a num_ctx saved in the model is what it will be loaded with. model_info in the same
    # answer holds the trained maximum, which is not used here
    parameters = _json(f"{root}/api/show", key, timeout, {"model": model}).get("parameters") or ""
    found = re.search(r"^num_ctx\s+(\d+)\s*$", parameters, re.M)
    return _positive(int(found[1])) if found else None


def _lm_studio(root: str, model: str, key: str | None, timeout: float) -> int | None:
    lengths = []
    for entry in _json(f"{root}/api/v1/models", key, timeout)["models"]:
        for loaded in entry.get("loaded_instances") or []:
            if model in (entry.get("key"), loaded.get("id")):
                lengths.append(_positive(loaded["config"].get("context_length")))
    known = [length for length in lengths if length]
    return min(known) if known else None  # loaded more than once: the smallest is the one that cuts


def _with_tag(name: str) -> str:
    """Ollama reads a name without a tag as :latest."""
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


def _positive(value) -> int | None:
    return value if type(value) is int and value > 0 else None


def _json(url: str, key: str | None, timeout: float, body: dict | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
        return json.load(response)
