"""The size check, against a small local server that answers like Ollama or LM Studio."""

import json
import socket
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from copilot import context_size, providers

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


def test_documents_that_fit_say_nothing():
    assert context_size.documents_warning(PRICE_LIST, 4096, "Ollama") is None


def test_documents_that_are_too_big_say_what_to_do():
    warning = context_size.documents_warning(CONTRACTS, 8192, "Ollama")
    assert "don't fit" in warning
    assert "8,192" in warning
    assert "Raise the context length in Ollama or remove some documents" in warning


def test_unknown_context_or_no_documents_say_nothing():
    assert context_size.documents_warning(CONTRACTS, None, "Ollama") is None
    assert context_size.documents_warning("", 4096, "Ollama") is None


def test_an_italian_document_is_counted_on_the_safe_side():
    tokens = context_size.estimate_tokens(CONTRATTI)
    assert tokens > len(CONTRATTI) / 3.5  # the usual 4 characters a token would count too few
    # 4 characters a token says this fits, the safe count says it doesn't
    context = len(CONTRATTI) // 4 + context_size.RESERVED_TOKENS
    assert context_size.documents_warning(CONTRATTI, context, "Ollama")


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
