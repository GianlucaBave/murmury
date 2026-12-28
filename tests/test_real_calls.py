"""The real meetings eval (evals/real_calls.py) and the rules it shares with the app (listen.LineCutter, turns.Turns).
No recording is downloaded and no model runs: the audio is made here, the transcript and the answers are fakes."""

import json
import wave

import numpy as np
import pytest

from copilot.audio import FRAME, SAMPLE_RATE
from copilot.pipeline import Show
from evals import real_calls
from evals.real_calls import Heard


def tone(seconds: float, level: float = 0.1) -> np.ndarray:
    return np.full(round(seconds * SAMPLE_RATE / FRAME) * FRAME, level, dtype=np.float32)


def save(path, audio) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes((audio * 32767).astype(np.int16).tobytes())


def heard(text, started, seconds=2.0, stt=0.2) -> Heard:
    return Heard(text, started, started + seconds + 0.4, started + seconds + 0.4 + stt, seconds)


def test_lines_are_cut_with_their_times():
    audio = np.concatenate([tone(3, 0), tone(1.5), tone(1, 0), tone(0.3), tone(1, 0), tone(2.1), tone(1, 0)])
    lines = real_calls.hear(audio, lambda samples, vocabulary: f"{len(samples) / SAMPLE_RATE:.1f} s")
    assert [line.text for line in lines] == ["1.5 s", "2.1 s"]  # 0.3 s of sound is too short to be a line
    assert [line.started for line in lines] == pytest.approx([3.0, 6.8], abs=0.04)
    assert lines[0].ended == pytest.approx(4.9, abs=0.04) and lines[0].ready >= lines[0].ended


def test_a_quiet_recording_can_be_brought_to_a_normal_level():
    quiet = np.concatenate([tone(5, 0.0001), tone(5, 0.004)])
    assert real_calls.hear(quiet, lambda *a: "x") == []
    louder = real_calls.at_normal_level(quiet)
    assert louder.max() == pytest.approx(real_calls.NORMAL_LEVEL, rel=0.01)
    assert real_calls.at_normal_level(tone(1, 0)).max() == 0  # silence stays silence


def test_an_answer_the_question_outran_is_thrown_away(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(real_calls.time, "perf_counter", lambda: clock[0])

    class Copilot:
        remembered = []

        def remember(self, question, text):
            self.remembered.append(question)

    def respond(copilot, line, before):
        clock[0] += 5  # every answer takes 5 s to its first text and 1 s more to the end
        yield Show("live-chunk", "a", clock[0])
        clock[0] += 1
        yield Show("live-done", "answer", clock[0])

    monkeypatch.setattr(real_calls.pipeline, "respond", respond)
    lines = [heard("What does it", 0), heard("cost?", 3), heard("Thanks.", 60)]
    turns = real_calls.join(lines)
    replies = real_calls.answer(Copilot(), lines, turns)
    assert [turn.continued for turn in turns] == [False, True, False]
    assert [r.finished for r in replies] == [False, True, True]
    assert replies[0].wait is None  # it had shown nothing yet when the question went on
    assert replies[1].wait == pytest.approx(5.2)
    assert Copilot.remembered == ["What does it cost?", "Thanks."]


def test_the_report_and_reusing_the_lines(tmp_path, monkeypatch, capsys):
    save(tmp_path / "M1.wav", np.concatenate([tone(2), tone(2, 0), tone(3), tone(9, 0), tone(1), tone(1, 0)]))
    monkeypatch.setattr(real_calls.listen, "transcribe", lambda samples, vocabulary="": "words")
    out = tmp_path / "run.json"
    assert real_calls.main(["M1", "--folder", str(tmp_path), "--json", str(out)]) == 0
    assert "3 lines became 2 questions" in capsys.readouterr().out
    monkeypatch.setattr(real_calls, "hear", None)  # not called again
    assert real_calls.main(["M1", "--reuse", str(out)]) == 0
    assert "3 lines became 2 questions" in capsys.readouterr().out
    assert json.loads(out.read_text())["M1"]["summary"]["longest_question_seconds"] == pytest.approx(5, abs=0.1)
    assert real_calls.main(["M2", "--reuse", str(out)]) == 2


def test_a_missing_recording_is_said_and_download_keeps_what_is_there(tmp_path, capsys):
    assert real_calls.main(["M1", "--folder", str(tmp_path)]) == 2
    assert "--download" in capsys.readouterr().err
    source = tmp_path / "source.wav"
    save(source, tone(1))
    folder = tmp_path / "ami"
    path = real_calls.download("M1", folder, source.as_uri())
    assert len(real_calls.read(path)) == len(tone(1)) and [p.name for p in folder.iterdir()] == ["M1.wav"]
    source.unlink()
    assert real_calls.download("M1", folder, source.as_uri()) == path


def test_a_recording_in_another_format_is_refused(tmp_path):
    with wave.open(str(tmp_path / "x.wav"), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(44100)
        out.writeframes(b"\0" * 400)
    with pytest.raises(ValueError, match="one channel"):
        real_calls.read(tmp_path / "x.wav")
