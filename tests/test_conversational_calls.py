"""Offline checks for call scripts. No model, network, or audio files required."""

import json
from collections import Counter
from pathlib import Path

import pytest

from evals import skip
from evals.render_calls import prompts, rendering

ROOT = Path(__file__).resolve().parents[1] / "evals" / "fixtures"
CALLS = {p.stem.removeprefix("call-"): p for p in ROOT.glob("call-*.json")}

# Human-reviewed answer key. Each numbered turn has a request cue in its own
# language and a supporting passage in the lamp sheet. A keyword alone is
# insufficient: several skip turns quote the same figures or read questions.
KEY = {
    "it-preventivo": {4: ("servirebbe", "$120"), 6: ("tasse", "tax not included"),
                      11: ("che colori", "graphite"), 14: ("comprare a parte", "cable included")},
    "it-mensola": {4: ("quanto fa", "42 cm"), 6: ("piegare", "flexible arm"),
                   11: ("zavorrata", "weighted base"), 13: ("il peso", "1.1 kg")},
    "it-vetrina": {6: ("in lumen", "800 lumens"), 8: ("abbassare", "dimmable"),
                   12: ("quanti kelvin", "2700 K to 6000 K")},
    "it-pacco": {4: ("cosa dovrei trovare", "Quick start card"), 9: ("attacco", "USB-C"),
                 11: ("quanto è lungo", "1.5 m"), 15: ("quanti watt", "9 W")},
    "de-schicht": {5: ("runterdrehen", "dimmable"), 7: ("wie viel lumen", "800 lumens"),
                   11: ("untere grenze", "2700 K"), 14: ("wie viel watt", "9 W")},
    "de-muster": {6: ("welche farben", "graphite"), 9: ("starr", "flexible arm"),
                  13: ("beschwerten", "weighted base"), 15: ("wie viel wiegt", "1.1 kg")},
    "de-angebot": {4: ("in dollar kostet", "$120"), 6: ("steuer", "tax not included"),
                   12: ("außer der lampe", "Quick start card"), 14: ("welchen anschluss", "USB-C")},
    "de-aufbau": {6: ("wie hoch", "42 cm"), 9: ("wie lang", "1.5 m"),
                  13: ("welche arbeitsplätze", "study desks")},
    "en-studio": {6: ("how many lumens", "800 lumens"), 8: ("dim the lamp", "dimmable"),
                  12: ("coolest setting", "6000 K"), 14: ("warm end", "2700 K")},
    "en-move": {5: ("how much the lamp weighs", "1.1 kg"), 8: ("bend it", "flexible arm"),
                10: ("how tall", "42 cm"), 14: ("base weighted", "weighted base")},
    "en-grant": {4: ("costs before tax", "$120"), 8: ("tax on", "tax not included"),
                 12: ("what ships", "Quick start card"), 14: ("how long", "1.5 m")},
    "en-counter": {5: ("which colors", "graphite"), 10: ("power draw", "9 W"),
                   12: ("come with", "cable included"), 15: ("what kind of light", "LED")},
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_language_and_kind_coverage():
    assert CALLS.keys() == KEY.keys()
    hard = {row["kind"] for row in read(ROOT / "skip-lines-hard.json")["lines"]}
    for lang in ("it", "de", "en"):
        calls = [read(p)["lines"] for name, p in CALLS.items() if name.startswith(lang + "-")]
        assert len(calls) >= 4
        counts = Counter(row["kind"] for call in calls for row in call)
        assert sum(counts.values()) >= 60
        assert set(counts) == hard | {"conversation", "unfinished", "question"}
        assert all(counts[kind] >= 4 for kind in counts), counts


@pytest.mark.parametrize("name", sorted(KEY))
def test_call_turns(name):
    data = read(CALLS[name])
    assert data["document"] == "product-a.md"
    sheet = (ROOT / data["document"]).read_text(encoding="utf-8")
    rows = data["lines"]
    document, loaded = skip.load(CALLS[name])
    assert document == ROOT / "product-a.md"
    assert [turn.text for turn in loaded] == [row["line"] for row in rows]
    assert {row["speaker"] for row in rows} == {"S1", "S2"}
    assert {i for i, row in enumerate(rows, 1) if row["expect"] == "answer"} == KEY[name].keys()
    previous = ""
    for i, row in enumerate(rows, 1):
        assert row["line"].strip() and row["lang"] == name[:2]
        assert row["before"] == previous
        previous = row["line"]
        if i in KEY[name]:
            cue, evidence = KEY[name][i]
            assert cue in previous.lower() and evidence in sheet
            assert row["kind"] not in {"reading aloud", "rhetorical questions", "conversation"}
        else:
            assert row["expect"] == "skip"
            assert row["kind"] not in {"question", "unfinished", "indirect questions"}


@pytest.mark.parametrize("lang", ["it", "de", "en"])
def test_long_turns_in_every_call(lang):
    labels = set()
    for name, path in CALLS.items():
        if not name.startswith(lang + "-"):
            continue
        long_turns = [turn for turn in skip.load(path)[1] if len(turn.text.split()) >= 50]
        assert long_turns, name
        labels.update(turn.expect for turn in long_turns)
    assert labels == {"answer", "skip"}


def test_dia_prompts():
    for name, path in CALLS.items():
        if not name.startswith("en-"):
            with pytest.raises(ValueError, match="English"):
                list(prompts(path))
            continue
        clips = list(prompts(path))
        assert len({filename for filename, _ in clips}) == len(clips)
        assert " ".join(text for _, text in clips) == " ".join(
            f"[{r['speaker']}] {r['line']}" for r in read(path)["lines"]
        )



def test_selected_call_takes():
    clips = {name: rendering(name, text)[1:]
             for key, path in CALLS.items() if key.startswith("en-")
             for name, text in prompts(path)}
    assert len(clips) == 20
    assert clips["call-en-counter-04.wav"][1] == 789
    assert clips["call-en-grant-07.wav"][1] == 567
    assert clips["call-en-counter-07.wav"] == (
        "[S1] Graphite it is. Why do we even pay for color samples? [S2] Ask the architect.", 100)
    assert clips["call-en-move-13.wav"] == (
        "[S1] Someone who's out of bubble wrap. Is the base weighted? [S2] Yeah, put that end down first.", 55)
    text, seed = clips["call-en-grant-10.wav"]
    assert seed == 2026 and text.count("[S1]") == 1 and text.endswith("What ships with the lamp?")
    assert clips["call-en-move-07.wav"][1] == 567
    assert clips["call-en-studio-04.wav"][1] == 789
    assert clips["call-en-studio-01.wav"][1] == 223
    assert rendering("call-en-move-13.wav", "[S1] Hi", 0)[2] == 0
