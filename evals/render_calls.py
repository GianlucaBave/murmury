# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["transformers==4.57.3", "torch==2.9.1", "soundfile==0.13.1", "librosa==0.11.0"]
# ///
"""Render short English call excerpts with Dia. See evals/calls.md."""

import argparse
import json
import re
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
MODEL = "nari-labs/Dia-1.6B-0626"


# Selected English takes. Keep the evaluation text and speaker labels intact.
TAKES = {
    "call-en-counter-04.wav": 789,
    "call-en-counter-07.wav": 100,
    "call-en-grant-07.wav": 567,
    "call-en-grant-10.wav": 2026,
    "call-en-move-07.wav": 567,
    "call-en-move-13.wav": 55,
    "call-en-studio-04.wav": 789,
}
SIMPLIFIED = {"call-en-counter-07.wav", "call-en-grant-10.wav", "call-en-move-13.wav"}


def rendering(name, text, seed=None):
    if name in SIMPLIFIED:
        # These takes used one tag per speaker change and no laugh cues.
        parts = re.split(r"(\[S[12]\])", text.replace("(laughs)", ""))
        previous = None
        for i in range(1, len(parts), 2):
            speaker = parts[i]
            if speaker == previous:
                parts[i] = ""
            previous = speaker
        text = "".join(parts).strip()
        # The first grant retry kept the spaces around removed speaker tags.
        if name != "call-en-grant-10.wav":
            text = " ".join(text.split())
    return name, text, TAKES.get(name, 223) if seed is None else seed


def prompts(path):
    rows = json.loads(path.read_text(encoding="utf-8"))["lines"]
    if not rows or any(row["lang"] != "en" for row in rows):
        raise ValueError("Dia requires an English dialogue")
    # Bound the spoken text per clip. Never speak the labels or repeat 'before'.
    for start in range(0, len(rows), 3):
        turns = rows[start:start + 3]
        text = " ".join(f"[{row['speaker']}] {row['line']}" for row in turns)
        yield f"{path.stem}-{start + 1:02d}.wav", text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="print prompts without loading Dia")
    parser.add_argument("--seed", type=int, help="override all selected seeds")
    args = parser.parse_args()
    clips = [rendering(name, text, args.seed)
             for path in sorted(FIXTURES.glob("call-en-*.json"))
             for name, text in prompts(path)]
    if not clips:
        parser.error("No English calls found")
    if args.dry_run:
        for name, text, seed in clips:
            print(name, seed, text)
        return

    import torch
    from transformers import AutoProcessor, DiaForConditionalGeneration, set_seed

    args.output.mkdir(parents=True, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(MODEL)
    model = DiaForConditionalGeneration.from_pretrained(MODEL).to(device).eval()
    with torch.inference_mode():
        for name, text, seed in clips:
            set_seed(seed)
            inputs = processor(text=[text], padding=True, return_tensors="pt").to(device)
            tokens = model.generate(**inputs, max_new_tokens=3000)
            audio = processor.batch_decode(tokens)
            processor.save_audio(audio, str(args.output / name))
            print(name)


if __name__ == "__main__":
    main()
