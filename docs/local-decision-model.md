# Local decision model

Murmury can use Laya-MLX as a local yes/no gate before the answer model for
Ollama and LM Studio. It runs in-process on Apple Silicon; it is not an Ollama
model. The first inference downloads and caches the selected MLX checkpoint.
Later decisions run locally. The default checkpoint is
[`aac6fef/laya-mlx`](https://huggingface.co/aac6fef/laya-mlx), an English
421M-parameter checkpoint.

The decision asks whether a line requests information, an answer, an explanation,
a decision or an action from the user. Greetings, acknowledgements and statements
should be rejected. Only a confident negative decision skips the large model.
If loading, inference or result parsing fails, Murmury falls back to its existing
answer path: a question is never silently discarded by a broken decision model.

The adapter imports `laya_mlx` lazily. The optional dependency is intentionally
not declared in `pyproject.toml` pending maintainer approval in issue #20.
It must be installed separately on a supported Apple Silicon Mac after approval.
Laya-MLX requires macOS 14+ and Python 3.11+; this project currently requires
Python 3.12+.

The default confidence threshold is 0.80. This is a conservative initial setting,
not a claim of measured calibration. It must be adjusted only after reviewing
benchmark output.

## Result contract

The adapter follows the documented
[Laya-MLX Python API](https://jevlaya.cc/en/laya-mlx/USAGE#read-the-result).
A `noul` question returns P(true) at
`result["answers"]["is_question"]["noul"]`. The request uses the documented
`type: "noul"` question schema. No alternative key-name guessing is performed.

## Benchmark

Run on the Mac being measured:

```bash
uv run python -m evals.decision_benchmark
```

The benchmark includes `docs/demo/q3-review.md` as the document context reference
and labelled question/non-question utterances. It prints the chip, memory, questions
kept, non-questions skipped, false positives, false negatives and per-decision latency.
Do not compare the model's reported confidence with accuracy: the benchmark's labelled
utterances are the measure. Record the output in the PR; Apple Silicon measurements
must be collected on the actual target device.

## Model and package provenance

- **Python package:** [laya-mlx 0.12.0 on PyPI](https://pypi.org/project/laya-mlx/0.12.0/).
  PyPI lists maintainer account `aac6fef`, Apache-2.0, a 397.1 kB wheel and
  a 357.7 kB source archive (754.8 kB combined). PyPI reports no provenance
  attestations for these release files.
- **MLX port source:** [mizorewww/laya-mlx](https://github.com/mizorewww/laya-mlx),
  an independent port under Apache-2.0; it is not an official Convai Innovations release.
- **Weights:** [aac6fef/laya-mlx on Hugging Face](https://huggingface.co/aac6fef/laya-mlx).
  The checkpoint publisher is `aac6fef`; the model card declares Apache-2.0,
  lists 421M FP16 parameters and reports approximately 843 MB on disk.
  It is converted from the upstream `convaiinnovations/laya` checkpoint.

The package wheel and model weights are separate downloads. The wheel is about
0.4 MB; the first model load fetches approximately 843 MB of weights.
