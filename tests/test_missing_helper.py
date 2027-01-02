"""Tests for clear error reporting when the audiotap helper is missing or not executable."""

import io
import os
import subprocess
import threading
from concurrent.futures import Future
from types import SimpleNamespace

import numpy as np
import pytest

from copilot import audio as audio_source, listen
from copilot.listen import FRAME, AudioHelperError, StreamingTranscriber


class InlinePool:
    def submit(self, fn, *args, **kwargs) -> Future:
        future: Future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as error:
            future.set_exception(error)
        return future


class FakeSignal:
    def __init__(self):
        self.items = []

    def emit(self, *args):
        self.items.append(args[0] if len(args) == 1 else args)


def test_missing_helper_raises_clear_error_without_restarting(tmp_path, monkeypatch):
    missing = tmp_path / "audiotap"
    monkeypatch.setattr(audio_source, "AUDIOTAP", missing)
    monkeypatch.setattr(listen, "warm_up", lambda: None)

    real_popen = subprocess.Popen
    calls = []

    def counting_popen(args, **kwargs):
        calls.append(args)
        return real_popen(args, **kwargs)

    monkeypatch.setattr(audio_source.subprocess, "Popen", counting_popen)
    monkeypatch.setattr(listen.time, "sleep", lambda _: pytest.fail("should not sleep/retry on missing helper"))

    transcriber = StreamingTranscriber("system")
    transcriber.pool = InlinePool()
    ready, restarts = [], []

    with pytest.raises(AudioHelperError) as exc_info:
        list(transcriber.events(on_ready=lambda: ready.append(True), on_restart=restarts.append))

    message = str(exc_info.value)
    assert "audiotap" in message
    assert "CONTRIBUTING.md" in message
    assert calls == [[str(missing), "system"]]
    assert ready == []
    assert restarts == []


@pytest.mark.parametrize("filename", ["audiotap", "audiotap.exe"])
def test_error_message_names_platform_helper_path(tmp_path, monkeypatch, filename):
    helper = tmp_path / "audiotap" / filename
    monkeypatch.setattr(audio_source, "_ROOT", tmp_path)
    monkeypatch.setattr(audio_source, "AUDIOTAP", helper)
    monkeypatch.setattr(listen, "warm_up", lambda: None)

    with pytest.raises(AudioHelperError) as exc_info:
        list(listen.listen("system"))

    message = str(exc_info.value)
    assert f"audiotap/{filename}" in message
    assert "CONTRIBUTING.md" in message


def test_non_executable_helper_raises_clear_error_without_restarting(tmp_path, monkeypatch):
    helper = tmp_path / "audiotap"
    helper.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(audio_source, "AUDIOTAP", helper)
    monkeypatch.setattr(listen, "warm_up", lambda: None)

    calls = []

    def deny_popen(args, **kwargs):
        calls.append(args)
        raise PermissionError(13, "Permission denied", str(helper))

    monkeypatch.setattr(audio_source.subprocess, "Popen", deny_popen)
    monkeypatch.setattr(listen.time, "sleep", lambda _: pytest.fail("should not sleep/retry on PermissionError"))

    transcriber = StreamingTranscriber("system")
    transcriber.pool = InlinePool()
    ready, restarts = [], []

    with pytest.raises(AudioHelperError) as exc_info:
        list(transcriber.events(on_ready=lambda: ready.append(True), on_restart=restarts.append))

    message = str(exc_info.value)
    assert "audiotap" in message
    assert "CONTRIBUTING.md" in message
    assert calls == [[str(helper), "system"]]
    assert ready == []
    assert restarts == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX execute permission check")
def test_non_executable_file_raises_audio_helper_error_on_posix(tmp_path, monkeypatch):
    helper = tmp_path / "audiotap"
    helper.write_text("#!/bin/sh\n", encoding="utf-8")
    helper.chmod(0o644)
    monkeypatch.setattr(audio_source, "AUDIOTAP", helper)
    monkeypatch.setattr(listen, "warm_up", lambda: None)

    transcriber = StreamingTranscriber("system")
    transcriber.pool = InlinePool()

    with pytest.raises(AudioHelperError) as exc_info:
        list(transcriber.events())

    message = str(exc_info.value)
    assert "audiotap" in message
    assert "CONTRIBUTING.md" in message


def test_listen_raises_audio_helper_error_when_missing(tmp_path, monkeypatch):
    missing = tmp_path / "audiotap"
    monkeypatch.setattr(audio_source, "AUDIOTAP", missing)
    monkeypatch.setattr(listen, "warm_up", lambda: None)

    with pytest.raises(AudioHelperError) as exc_info:
        list(listen.listen("system"))

    message = str(exc_info.value)
    assert "audiotap" in message
    assert "CONTRIBUTING.md" in message


def test_app_start_emits_status_and_stops_when_helper_missing(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from copilot import app

    doc = tmp_path / "notes.md"
    doc.write_text("hello", encoding="utf-8")
    missing = tmp_path / "audiotap"

    monkeypatch.setattr(audio_source, "AUDIOTAP", missing)
    monkeypatch.setattr(listen, "warm_up", lambda: None)
    monkeypatch.setattr(app.material, "load", lambda paths: [SimpleNamespace(name="notes.md", warning=None)])
    monkeypatch.setattr(app.material, "as_prompt", lambda sources: "hello")
    monkeypatch.setattr(
        app.providers,
        "provider",
        lambda provider_id: SimpleNamespace(id="ollama", name="Ollama · local", key_required=False, base_url=""),
    )
    monkeypatch.setattr(app.providers, "with_address", lambda provider, address: provider)
    monkeypatch.setattr(app.providers, "api_key", lambda provider_id: ("", None))

    class FakeCopilot:
        system = "hello"

        def __init__(self, *args, **kwargs):
            pass

        def warm(self):
            return SimpleNamespace(input=10, cache_read=0, cache_write=0)

    monkeypatch.setattr(app, "OpenAICopilot", FakeCopilot)

    bridge = SimpleNamespace(
        status=FakeSignal(),
        sources=FakeSignal(),
        loaded=FakeSignal(),
        warning=FakeSignal(),
        heard=FakeSignal(),
        card=FakeSignal(),
        answer=FakeSignal(),
    )
    args = SimpleNamespace(
        docs=[str(doc)],
        provider="ollama",
        address="",
        situation="test",
        model="llama3",
        style="concise",
        prepare=0,
        vocabulary="",
    )
    holder = {}
    ready = threading.Event()

    app.start(ready, holder, bridge, args)

    assert ready.is_set()
    assert bridge.status.items[-1] != "Loading speech model…"
    assert "audiotap" in bridge.status.items[-1]
    assert "CONTRIBUTING.md" in bridge.status.items[-1]


def test_existing_helper_streams_normally(monkeypatch):
    audio = np.concatenate([
        np.full(21 * FRAME, 0.1, dtype=np.float32),
        np.zeros(30 * FRAME, dtype=np.float32),
    ])

    class FakeTap:
        def __init__(self):
            self.stdout = io.BytesIO(audio.tobytes())
            self.terminated = False

        def terminate(self):
            self.terminated = True

    tap = FakeTap()
    monkeypatch.setattr(audio_source.subprocess, "Popen", lambda args, **kwargs: tap)
    monkeypatch.setattr(listen, "transcribe", lambda samples, vocabulary="": f"ok:{len(samples)}")

    transcriber = StreamingTranscriber("system")
    transcriber.pool = InlinePool()
    ready = []

    events = list(transcriber._run(on_ready=lambda: ready.append(True)))

    assert ready == [True]
    assert [event.kind for event in events] == ["partial", "final"]
    assert tap.terminated
