# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["transformers==4.57.3", "torch==2.9.1", "soundfile==0.13.1", "librosa==0.11.0"]
# ///
"""Render short English call excerpts with Dia. See evals/calls.md."""

import argparse
import json
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
MODEL = "nari-labs/Dia-1.6B-0626"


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
    parser.add_argument("--seed", type=int, default=223)
    args = parser.parse_args()
    clips = [clip for path in sorted(FIXTURES.glob("call-en-*.json")) for clip in prompts(path)]
    if not clips:
        parser.error("No English calls found")
    if args.dry_run:
        for name, text in clips:
            print(name, text)
        return

    import torch
    from transformers import AutoProcessor, DiaForConditionalGeneration, set_seed

    args.output.mkdir(parents=True, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(MODEL)
    model = DiaForConditionalGeneration.from_pretrained(MODEL).to(device).eval()
    with torch.inference_mode():
        for name, text in clips:
            set_seed(args.seed)
            inputs = processor(text=[text], padding=True, return_tensors="pt").to(device)
            tokens = model.generate(**inputs, max_new_tokens=3000)
            audio = processor.batch_decode(tokens)
            processor.save_audio(audio, str(args.output / name))
            print(name)


if __name__ == "__main__":
    main()
