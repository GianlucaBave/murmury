# Local decision model

Murmury can use Laya-MLX as a small, local yes/no gate before the answer model for
Ollama and LM Studio. It runs in-process on Apple Silicon; it is not an Ollama model.
The first inference downloads and caches the selected MLX checkpoint. Later decisions
run locally. The default checkpoint is `aac6fef/laya-mlx` (English, 421M parameters).

The decision asks whether a line requests information, an answer, an explanation,
a decision or an action from the user. Greetings, acknowledgements and statements
should be rejected. Only a confident negative decision skips the large model.
If loading, inference or result parsing fails, Murmury falls back to its existing
answer path: a question is never silently discarded by a broken decision model.

The model is optional and lazy-loaded. Install it on Apple Silicon with:

```bash
uv sync --extra decision
```

The dependency is pinned in the project extra. The default confidence threshold is
0.80; this is a conservative initial setting, not a claim of measured calibration.
It must be adjusted only after reviewing the benchmark output.

## Benchmark

Run on the Mac being measured:

```bash
uv run python -m evals.decision_benchmark
```

The benchmark includes `docs/demo/q3-review.md` as the document context reference
and labelled question/non-question utterances. It prints the chip, memory, questions
kept, non-questions skipped, false positives, false negatives and per-decision latency.
Do not compare the model's reported confidence with accuracy: the benchmark's labelled
utterances are the measure. Record the output in the PR; no Apple Silicon measurements
are checked into source control until run on the actual device.

Laya-MLX is an independent Apache-2.0 MLX port of Laya, not an official Convai
Innovations release. Its own M3 Max benchmark is not a Murmury measurement.
