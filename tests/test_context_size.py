"""The size check, against a small local server that answers like Ollama or LM Studio."""

import json
import socket
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from copilot import context_size, providers
from copilot.answer import PRESETS, Style
from copilot.openai_copilot import OpenAICopilot, answer_limit, system_prompt

PRICE_LIST = "Basic plan: 40 euros per seat per month. Setup: 200 euros, once."
CONTRACTS = "The supplier delivers within thirty days of the order. " * 2000
CONTRATTI = "Il fornitore è tenuto a consegnare la merce entro trenta giorni dalla conferma dell'ordine. " * 40


@contextmanager
def server(answers, wait=0):
    """Serves {path: JSON answer} and yields the address and the paths that were asked for."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            asked.append(self.path)
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            time.sleep(wait)
            reply = answers.get(self.path)
            try:
                if isinstance(reply, str):
                    self.send_response(302)
                    self.send_header("Location", reply)
                    self.end_headers()
                    return
                self.send_response(404 if reply is None else 200)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())
            except OSError:
                pass  # the client gave up waiting

        do_GET = do_POST = answer

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", asked
    finally:
        httpd.shutdown()
        httpd.server_close()


def at(provider_id, address):
    return providers.with_address(providers.provider(provider_id), address)


def running(name, length):
    return {"models": [{"name": name, "model": name, "context_length": length}]}


def call(documents, style=Style()):
    """The system message of a call with these documents, as the server gets it."""
    return system_prompt(documents, "a sales call", style)


def warning(documents, context, style=Style()):
    return context_size.size_warning(call(documents, style), style, context, "Ollama")


def test_documents_that_fit_say_nothing():
    assert warning(PRICE_LIST, 4096) is None


def test_documents_that_are_too_big_say_what_to_do():
    text = warning(CONTRACTS, 8192)
    assert "don't fit" in text
    assert "8,192" in text
    assert "Raise the context length in Ollama or remove some documents" in text


def test_unknown_context_says_nothing():
    assert warning(CONTRACTS, None) is None


def test_the_instructions_the_history_and_the_answer_are_counted():
    """Documents that fit alone, but not with everything else a question sends."""
    alone = context_size.estimate_tokens(CONTRATTI)
    instructions = context_size.estimate_tokens(call(""))
    after = context_size.reserved_tokens(Style())
    assert instructions > 1500 and after > 1000
    assert warning(CONTRATTI, alone + 1000)  # room for the documents and a little more is not enough
    assert warning(CONTRATTI, alone + instructions + after - 10)
    assert warning(CONTRATTI, alone + instructions + after + 10) is None


def test_the_check_counts_what_the_copilot_sends():
    style = Style(lines=5)
    copilot = OpenAICopilot(PRICE_LIST, "a sales call", providers.provider("ollama"), "local", "llama3.2", style)
    assert copilot.system == call(PRICE_LIST, style)
    limits = []

    class NoText(list):
        def close(self):
            pass

    copilot._call = lambda content, limit: limits.append(limit) or NoText()
    list(copilot.answer("How much is it?"))
    assert limits == [answer_limit(style)]


def test_longer_answers_reserve_more_room():
    assert context_size.reserved_tokens(PRESETS["Short"]) < context_size.reserved_tokens(PRESETS["Detailed"])
    for style in PRESETS.values():
        assert context_size.reserved_tokens(style) > answer_limit(style)


def test_an_italian_document_is_counted_on_the_safe_side():
    assert context_size.estimate_tokens(CONTRATTI) > len(CONTRATTI) / 3.5  # the usual 4 characters counts too few


@pytest.mark.parametrize("table, qwen", [
    ("4500,1200,9800,2026-01-15\n" * 100, 2600),
    ("B4=1,200 | C4=3,500\n" * 100, 1800),
])
def test_a_table_of_numbers_counts_a_token_a_digit(table, qwen):
    """`qwen` is what Qwen's own tokenizer counts. Four characters a token would say a third of it."""
    assert context_size.estimate_tokens(table) >= qwen * 0.95
    assert context_size.estimate_tokens(table) >= sum(c.isdigit() for c in table)


def test_a_price_table_that_would_be_cut_is_reported():
    table = "4500,1200,9800,2026-01-15\n" * 200  # 5,200 tokens, 1,734 at 3 characters a token
    assert warning(table, 8192)
    assert warning(table[:len(table) // 4], 8192) is None


def test_once_the_call_started_the_real_context_decides():
    title, text = context_size.call_warning(call(CONTRACTS), Style(), 2051, 4096, "Ollama")
    assert title == "Your documents may not fit in Ollama" and "4,096" in text
    assert context_size.call_warning(call(PRICE_LIST), Style(), 1400, 8192, "Ollama") is None


def test_once_the_call_started_without_a_known_context_a_short_read_means_cut():
    title, text = context_size.call_warning(call(CONTRACTS), Style(), 2051, None, "LM Studio")
    assert title == "LM Studio cut your documents" and "2,051" in text
    assert context_size.call_warning(call(PRICE_LIST), Style(), 1400, None, "LM Studio") is None
    assert context_size.call_warning(call(PRICE_LIST), Style(), 0, None, "LM Studio") is None  # no usage reported


def test_other_scripts_count_a_token_a_character():
    assert context_size.estimate_tokens("価格表") == 3


@pytest.mark.parametrize("asked_for", ["llama3.2", "llama3.2:latest"])
def test_ollama_uses_the_loaded_context(asked_for):
    with server({"/api/ps": running("llama3.2:latest", 4096)}) as (address, asked):
        assert context_size.context_in_use(at("ollama", address), asked_for) == 4096
    assert asked == ["/api/ps"]


def test_ollama_uses_num_ctx_when_the_model_is_not_loaded():
    answers = {"/api/ps": running("qwen3:8b", 4096), "/api/show": {"parameters": "stop \"<end>\"\nnum_ctx    16384"}}
    with server(answers) as (address, _):
        assert context_size.context_in_use(at("ollama", address), "gemma3:12b") == 16384


def test_ollama_maximum_alone_is_unknown():
    answers = {"/api/ps": {"models": []}, "/api/show": {"model_info": {"llama.context_length": 131072}}}
    with server(answers) as (address, _):
        assert context_size.context_in_use(at("ollama", address), "llama3.2") is None


def lm_studio_model(*lengths):
    loaded = [{"id": f"qwen3-8b:{n}", "config": {"context_length": length}} for n, length in enumerate(lengths)]
    return {"/api/v1/models": {"models": [
        {"key": "qwen3-8b", "loaded_instances": loaded, "max_context_length": 131072}]}}


@pytest.mark.parametrize("lengths,expected", [((8192,), 8192), ((32768, 4096), 4096), ((), None)])
def test_lm_studio_uses_the_loaded_context_and_never_the_maximum(lengths, expected):
    with server(lm_studio_model(*lengths)) as (address, _):
        assert context_size.context_in_use(at("lm-studio", address), "qwen3-8b") == expected


def test_a_server_that_is_off_is_unknown():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        address = f"http://127.0.0.1:{free.getsockname()[1]}"
        for provider_id in ("ollama", "lm-studio"):
            assert context_size.context_in_use(at(provider_id, address), "llama3.2", timeout=0.5) is None


def test_a_slow_server_is_unknown_after_the_timeout():
    with server({"/api/ps": running("llama3.2", 4096)}, wait=1) as (address, _):
        assert context_size.context_in_use(at("ollama", address), "llama3.2", timeout=0.2) is None


@pytest.mark.parametrize("answer", [[], {}, {"models": None}, {"models": ["llama3.2"]}, running("llama3.2", "4096")])
def test_an_answer_in_another_shape_is_unknown(answer):
    with server({"/api/ps": answer}) as (address, _):
        assert context_size.context_in_use(at("ollama", address), "llama3.2") is None


def test_only_the_address_the_person_set_is_asked():
    with server({"/api/ps": running("llama3.2", 4096)}) as (elsewhere, asked):
        with server({"/api/ps": f"{elsewhere}/api/ps"}) as (address, _):
            assert context_size.context_in_use(at("ollama", address), "llama3.2") is None
    assert asked == []


def test_cloud_services_are_not_asked():
    assert context_size.context_in_use(providers.provider("openai"), "gpt-5-mini") is None
