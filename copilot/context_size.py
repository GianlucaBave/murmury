"""Does a call fit in the context of a local model?

Ollama and LM Studio cut what does not fit without an error. This compares everything a question sends (the
instructions, the documents, the earlier questions and answers) and the answer with the context the server has
loaded, which is often much smaller than the maximum the model supports. When only the maximum is known, or the
server does not answer, the context is unknown and there is nothing to say.

context_in_use() asks the server and can wait up to its timeout for each request: call it off the UI thread.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import urllib.request

from .answer import Style
from .openai_copilot import HISTORY_TURNS, answer_limit
from .providers import Provider

TIMEOUT = 2.0            # seconds for each request
CHARACTERS_A_TOKEN = 3   # English runs about 4; Italian and German less, so 3 counts too many rather than too few
QUESTION_TOKENS = 100    # a question heard on the call, with the line before it
TOKENS_A_WORD = 3        # in an earlier answer: Italian and German words often take two or three
SOURCE_TOKENS = 15       # the [source] after each line of an earlier answer

_NUMBERS = re.compile(r"[0-9]|(?<=[0-9])[^0-9 ]|[^0-9 ](?=[0-9])")  # a digit, or what touches one
_OTHER_SCRIPTS = re.compile(r"(?<![0-9])[^\x00-\u024f](?![0-9])")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Only the address the person set is asked, not one it points to."""

    def redirect_request(self, *args, **kwargs):
        return None


def estimate_tokens(text: str) -> int:
    """About how many tokens the text takes, on the high side.

    Gemma and Qwen give every digit its own token, and in a table what touches a digit too ("B4=1,200"), so
    these count one each. So does a character outside the Latin scripts. The rest shares tokens."""
    numbers = len(_NUMBERS.findall(text))
    other = len(_OTHER_SCRIPTS.findall(text))
    return numbers + other + math.ceil((len(text) - numbers - other) / CHARACTERS_A_TOKEN)


def reserved_tokens(style: Style) -> int:
    """Room for what comes after the system message: the earlier questions and answers, the question, the answer.

    The answer being written gets its full limit. The earlier ones are as long as the style asks for."""
    words = style.say_words + style.lines * style.line_words
    earlier = words * TOKENS_A_WORD + style.lines * SOURCE_TOKENS
    return HISTORY_TURNS * (QUESTION_TOKENS + earlier) + QUESTION_TOKENS + answer_limit(style)


def size_warning(system: str, style: Style, context: int | None, server: str) -> str | None:
    """What to tell the person when the call is too big, or None when it fits or the context is unknown.

    `system` is the whole system message, as the server gets it (openai_copilot.system_prompt)."""
    if not context:
        return None
    needed = estimate_tokens(system) + reserved_tokens(style)
    if needed <= context:
        return None
    return (f"These documents don't fit: the call needs about {needed:,} tokens and {server} is set to {context:,}. "
            f"Raise the context length in {server} or remove some documents.")


def call_warning(system: str, style: Style, read: int, context: int | None, server: str) -> tuple[str, str] | None:
    """The card to show once the call has started, as (title, text), or None. `read` is how many tokens of the
    first message the server says it read.

    The model is loaded by then, so its context is usually known. When it is not, a server that read far fewer
    tokens than the text has (documents run 2-4 characters a token) has cut it."""
    if context:
        warning = size_warning(system, style, context, server)
        return (f"Your documents may not fit in {server}", warning) if warning else None
    if 0 < read < len(system) / 6:
        return (f"{server} cut your documents",
                f"Only the last {read:,} tokens reached the model, so answers will miss most of them. "
                f"Raise the context length in {server} and start again.")
    return None


def context_in_use(service: Provider, model: str, key: str | None = None, timeout: float = TIMEOUT) -> int | None:
    """The context length the server runs this model with, or None when it cannot be known.

    `service` is the provider at the address the person set (providers.with_address)."""
    ask = SERVICES.get(service.id)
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


SERVICES = {"ollama": _ollama, "lm-studio": _lm_studio}  # the ones that say the context in use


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
