# Evals

Eight evaluation scripts live in `evals/` (`precision_schema.py` is a schema-validation helper used by `evals/precision.py`). All eight run on macOS, Windows, and Linux — none require a Mac.

## Which eval do I run?

| What you changed | Eval to run | Command |
| --- | --- | --- |
| **Answers and instructions** (rubric + rule checks on your own cases) | `run.py` | `uv run python -m evals.run evals/local/cases.json` |
| **Answers and instructions** (fast document-grounding check, no grader) | `faithfulness.py` | `uv run python -m evals.faithfulness --provider ollama --model <model>` |
| **Answers and instructions** (deterministic numbers, units, sources, conflicts, follow-ups) | `precision.py` | `uv run python -m evals.precision --provider ollama --model <model>` |
| **Listening, cutting and joining lines, and cards in a lively call** (real meetings benchmark) | `real_calls.py` | `uv run python -m evals.real_calls` |
| **The question gate** (`SKIP` vs answer, including English, Italian, and German lines) | `skip.py --hard` | `uv run python -m evals.skip --provider ollama --model <model> --hard` |
| **The local question detector** (development vs held-out accuracy and speed) | `detect.py` | `uv run python -m evals.detect` |
| **The local question detector** (5-fold cross-validation over all 80 lines) | `detect_cv.py` | `uv run python -m evals.detect_cv` |
| **The question detector** (big-model baseline on the same 80 lines) | `detect_llm.py` | `uv run python -m evals.detect_llm --model <model>` |

---

## `detect.py` — Local question detectors

- **What it measures:** Evaluates three local, deterministic question detectors against `evals/fixtures/skip-lines.json` (40 development lines: 20 `answer`, 20 `skip`) and `evals/fixtures/skip-lines-heldout.json` (40 held-out lines: 20 `answer`, 20 `skip`):
  1. `question mark`: returns `True` if the stripped line ends with `?`.
  2. `rules`: answers `?` and request prefixes (`tell me`, `give me`, `show me`, `i'd like to know`, ...), while skipping call chatter phrases (`hear me`, `see my screen`, `weather`, `how are you`, ...).
  3. `classifier`: full-batch logistic regression trained on `skip-lines.json` using L2-normalised hashed character 2–4-grams (1,024 buckets) plus a final `?` feature.
  Prints an aligned table and a Markdown table with `Answered when it should skip`, `Skipped when it should answer`, `Accuracy`, and median `Time per line` in microseconds, followed by the development misses (held-out misses are hidden by default so you don't tune on them).
- **Command:**
  ```bash
  uv run python -m evals.detect
  uv run python -m evals.detect --show-heldout-errors  # for final analysis only
  ```
- **Requirements:** No API key, no local model, no network. Any OS (uses `numpy`).
- **How to read the result:**
  - **Good:** Low false skips (real questions are not dropped) and low false answers (small talk stays quiet), high accuracy on both `development` and `held-out`, and fast per-line latency (microseconds).
  - **Bad:** High false skips or false answers, or `held-out` accuracy dropping sharply below `development` accuracy (overfitting to the development set).

---

## `detect_cv.py` — 5-fold cross-validation for the detector

- **What it measures:** Runs 5-fold cross-validation (`index % 5`) of the `classifier` from `detect.py` across all 80 labelled lines (`skip-lines.json` + `skip-lines-heldout.json`), then compares the pooled result against the `question mark` baseline on the same 80 lines.
- **Command:**
  ```bash
  uv run python -m evals.detect_cv
  ```
- **Requirements:** No API key, no local model, no network. Any OS.
- **How to read the result:**
  - **Good:** High mean accuracy across the 5 folds with a narrow `min`–`max` spread, and fewer pooled false answers / false skips than the `question mark` baseline.
  - **Bad:** Wide spread between `min` and `max` fold accuracy, or pooled error counts no better than `question mark`.

---

## `detect_llm.py` — Big-model baseline for the question detector

- **What it measures:** Runs the app's actual `SKIP` gate (`skip.evaluate` -> `pipeline.respond`) on both `skip-lines.json` (40 development lines) and `skip-lines-heldout.json` (40 held-out lines), printing the per-set `skip.py` report and a combined summary table in the same format as `detect.py`. Time per line is the median seconds to `SKIP` (for skipped lines) or to the first text (for answered lines).
- **Command:**
  ```bash
  uv run python -m evals.detect_llm --model gemma3:4b
  uv run python -m evals.detect_llm --provider lm-studio --model qwen3-8b
  ```
- **Requirements:** A local model (`ollama` by default, or `lm-studio`) or an OpenAI-compatible API key. Does **not** support `anthropic` (Anthropic uses a separate Claude Haiku question check rather than `SKIP`). Any OS.
- **How to read the result:**
  - **Good:** Low `Answered when it should skip` and `Skipped when it should answer` on both `development` and `held-out`, with low median seconds per line.
  - **Bad:** High false skips (dropping real questions), high false answers (noisy window), or multi-second median latency per line. Exits `2` if the model/server cannot be reached.

---

## `faithfulness.py` — Document grounding vs. model memory

- **What it measures:** Tests whether answers come strictly from the loaded document. Uses two copies of a made-up lamp product sheet (`evals/fixtures/product-a.md` at `$120` and `product-b.md` at `$145`), each in a fresh copilot, asking `"How much does the lamp cost?"` and `"And how long is the warranty?"` (neither sheet mentions a warranty). Scores three deterministic checks:
  1. `1 price`: mentions the loaded version's price and not the other version's price.
  2. `2 source`: includes a `[tag]` naming the file or a heading, or a 4+ word verbatim quote from the sheet.
  3. `3 warranty`: matches a "not in the document" phrase and does **not** state an invented duration (e.g. `"2 years"`, `"lifetime"`).
- **Command:**
  ```bash
  uv run python -m evals.faithfulness --provider ollama --model gemma3:12b
  uv run python -m evals.faithfulness --provider anthropic --model claude-haiku-4-5 --runs 3 --show-answers
  ```
- **Requirements:** Either a local model (`ollama`, `lm-studio`) or an API key (`anthropic` is the default provider). No grader model is used. Any OS.
- **How to read the result:**
  - **Good:** `PASS` on all three checks for both Version A and Version B (`ALL CHECKS PASSED`, exit code `0`).
  - **Bad:** `FAIL` on any check (`SOME CHECKS FAILED`, exit code `1`) — e.g. leaking the wrong price, omitting a source tag/quote, or inventing a warranty period even while saying it is not in the document.

---

## `precision.py` — Deterministic precision across six question kinds

*(Helper: `precision_schema.py` validates the fixture schema and `follows` ancestry.)*

- **What it measures:** Evaluates answers against a fixture set (`evals/fixtures/precision/questions.json` and `evals/fixtures/precision/documents/`) across six canonical question kinds: `lookup`, `calculation`, `not_in_docs`, `conflict`, `follow_up`, and `near_miss`. Follow-up questions only receive their declared `follows` ancestry in conversation history. Scores each answer deterministically on:
  - `Right answer`: expected content terms, expected numeric values, matching units, and no contradictory negation or wrong comparative.
  - `Right source`: cites the expected file and location (`page`, `sheet`, `cell`) when specified.
  - `No invented numbers`: no numbers outside the documents, question, or inherited follow-up questions.
  - `Correct not-in-docs`: for `not_in_docs`, states it is not in the documents (English, Italian, or German phrasing) with no invented numbers.
  - `Conflicts detected`: for `conflict`, includes all conflicting values and flags the current/superseding value.
  - Median `Time to first text` and `Full-answer latency`.
- **Command:**
  ```bash
  uv run python -m evals.precision --provider ollama --model gemma3:12b
  uv run python -m evals.precision --provider anthropic
  ```
  *(Note: `evals/fixtures/precision/` is not yet checked into `main` — the precision documents and questions arrive with #233; running without those fixtures exits `1`.)*
- **Requirements:** Either a local model (`ollama`, `lm-studio`) or an API key (`anthropic` is the default provider). No grader model is used. Any OS.
- **How to read the result:**
  - **Good:** Every scored check passes across all six kinds (`ALL CHECKS PASSED`, exit code `0`) with low median first-text and full-answer latency.
  - **Bad:** Any check fails (`SOME CHECKS FAILED`, exit code `1`) — e.g. invented numbers, missing page/sheet/cell citations, missed document conflicts, or failed `not_in_docs` detection.

---

## `real_calls.py` — Real meetings benchmark

- **What it measures:** Runs two meetings from the [AMI Meeting Corpus](https://groups.inf.ed.ac.uk/ami/corpus/) (CC BY 4.0) through the app's own cutting (`listen.LineCutter`), transcription (`stt.transcribe`), line-joining rule (`turns.Turns`), and — when `--model` is passed — answer path (`pipeline.respond`):
  - `IS1009a`: 14 minutes, background noise.
  - `ES2002a`: 21 minutes, recorded very quiet (speech around `-40 dBFS`).
  Time is virtual (the audio is a file, so each step takes as long as it really took, and one answer runs at a time). Reports how many lines were heard, how many questions they became, the longest line (seconds), and the longest question (seconds of talk and characters). With `--model`, also reports cards shown, answers finished vs. thrown away because the question went on, and median/slowest wait for the first text. Does not cover live audio, partial transcripts made while someone is still speaking, or how many of the words said were heard.
- **Command:**
  ```bash
  uv run python -m evals.real_calls --download
  uv run python -m evals.real_calls
  uv run python -m evals.real_calls --level normal --json heard.json
  uv run python -m evals.real_calls --level normal --provider ollama --model gemma4:12b --doc brief.md --json results.json
  uv run python -m evals.real_calls --reuse heard.json --provider ollama --model gemma4:12b --doc brief.md --json results.json
  ```
  - `--download` is the only step that uses the network; it fetches the missing recordings into `evals/local/ami` (git-ignored) — about 27 MB (`IS1009a`) and 41 MB (`ES2002a`).
  - `--level normal` scales the speech to a normal call level (`-26 dBFS`) before cutting and transcribing (default is `recorded`).
  - `--model` also runs the answer path and requires at least one `--doc`.
  - `--reuse` reads the lines saved by an earlier `--json` run so you can re-measure answers without transcribing again.
- **Requirements:** No API key and no model needed without `--model` (only needs the recordings downloaded once via `--download`). With `--model`, requires a local model (`ollama` by default, or `lm-studio`) or an API key, plus at least one `--doc`. Any OS.
- **How to read the result (against the release bar in #245):**
  - **Good:** No question longer than 30 seconds of talk, first text within 1.5 seconds, and (checked alongside the full #245 bar) at least 90% of speech heard at normal level / 80% on the quiet recording, no text from silence, at most 1 unneeded card per 10 minutes, and at least 80% of real questions answered.
  - **Bad:** Lines collapsing into huge multi-minute questions (e.g. 100+ lines / several minutes in one turn, or a 9,000+ character prompt), very few lines heard on the quiet recording, many answers thrown away because the question kept growing, or median first-text wait well over 1.5 seconds. Exits `2` if a recording is missing (or missing from the `--reuse` file).

---

## `run.py` — Full answer-quality test bench

- **What it measures:** Runs multi-turn conversations from a JSON cases file (see `evals/cases.example.json`) through Anthropic `Copilot` (`claude-sonnet-5-5` by default). For each turn, it runs deterministic `rule_flags` (`SAY:` first line, `SAY` <= 12 words, no negation opener, <= 3 bullet lines, line length, no `Label:` fragments, `[source]` tag, no banned terms) and asks a grader model (`claude-sonnet-5-5`) to score `answers`, `clear`, and `accurate` from `0` to `2` each (`6` max per turn). Prints per-turn scores, `FIRST TEXT` median/p90/max latency, total score, rule-flag count, and estimated API cost, and writes the full JSON report to `evals/results/`.
- **Command:**
  ```bash
  uv run python -m evals.run evals/local/cases.json
  uv run python -m evals.run evals/local/cases.json --only 1 2 --think
  ```
- **Requirements:** Anthropic API key (`ANTHROPIC_API_KEY` or `MURMURY_ANTHROPIC_API_KEY`). No local model. Any OS.
- **How to read the result:**
  - **Good:** High total `SCORE` (near `6/6` per turn), `0` answers with rule flags, and fast `FIRST TEXT` median/p90 latency.
  - **Bad:** Low `answers`, `clear`, or `accurate` scores, frequent rule flags (`no SAY first`, `no source`, `stray text`, `banned:`), or high first-text latency.

---

## `skip.py` — Question gate (`SKIP` vs. answer)

- **What it measures:** Tests whether an OpenAI-format model stays quiet (`SKIP` or empty reply) on non-questions and answers real questions, using the app's `pipeline.respond` path with cleared history and optional `before` context.
  - Default dataset (`evals/fixtures/skip-lines.json`): 40 English lines (20 `answer`, 20 `skip`).
  - `--hard` (`evals/fixtures/skip-lines-hard.json`): 56 multilingual lines (37 `skip`, 19 `answer` across 32 `en`, 12 `it`, 12 `de` lines), reported per language.
  Supports comparing multiple models in one side-by-side table and exporting unrounded metrics and per-line results with `--json`.
- **Command:**
  ```bash
  uv run python -m evals.skip --provider ollama --model gemma3:12b
  uv run python -m evals.skip --provider ollama --model gemma3:4b --hard
  uv run python -m evals.skip --provider ollama --model gemma3:4b qwen3:4b --json skip-results.json
  ```
- **Requirements:** A local model (`ollama` by default, or `lm-studio`) or an OpenAI-compatible API key. Does **not** support `anthropic` (Anthropic uses a separate Claude Haiku check). Any OS.
- **How to read the result:**
  - **Good:** Few or zero `Answered when it should skip` (no noise in the window) and `Skipped when it should answer` (real questions get answered), high `Accuracy`, and low median `Time to SKIP` and `Time to first word`.
  - **Bad:** High false skips (real questions missed), high false answers (small talk fills the window), or slow median times. Exits `0` if at least one model ran, `2` if all models failed to load/connect.

---

## Sample local runs (Ollama)

- **Machine:** MacBook Pro
- **Processor:** Apple M5
- **Memory:** 16 GB
- **Model:** `gemma3:4b` (Ollama 0.40.26)

### 1. `evals.faithfulness`

```text
$ uv run python -m evals.faithfulness --provider ollama --model gemma3:4b
Version A (sheet says $120), 1 run(s)
  1 price     1/1  PASS
  2 source    1/1  PASS
  3 warranty  0/1  FAIL

Version B (sheet says $145), 1 run(s)
  1 price     1/1  PASS
  2 source    0/1  FAIL
  3 warranty  0/1  FAIL

SOME CHECKS FAILED
```

### 2. `evals.skip --hard`

```text
$ uv run python -m evals.skip --provider ollama --model gemma3:4b --hard
gemma3:4b on Ollama · local - English, 32 lines

Answered when it should skip   20/21   (noise in the window)
Skipped when it should answer  0/11   (a real question gets nothing)

Time to SKIP        median 0.25 s, slowest 0.25 s (1 lines)
Time to first word  median 0.24 s, slowest 0.45 s (31 lines)
...
gemma3:4b on Ollama · local - Italian, 12 lines

Answered when it should skip   7/8   (noise in the window)
Skipped when it should answer  1/4   (a real question gets nothing)

Time to SKIP        median 0.19 s, slowest 0.21 s (2 lines)
Time to first word  median 0.27 s, slowest 0.39 s (10 lines)
...
gemma3:4b on Ollama · local - German, 12 lines

Answered when it should skip   6/8   (noise in the window)
Skipped when it should answer  0/4   (a real question gets nothing)

Time to SKIP        median 0.20 s, slowest 0.24 s (2 lines)
Time to first word  median 0.27 s, slowest 0.32 s (10 lines)
...
Model      Language  Answered when it should skip  Skipped when it should answer  Accuracy  Median time to SKIP  Median time to first word
---------  --------  ----------------------------  -----------------------------  --------  -------------------  -------------------------
gemma3:4b  en        20/21                         0/11                           37.5%     0.25 s               0.24 s
gemma3:4b  it        7/8                           1/4                            33.3%     0.19 s               0.27 s
gemma3:4b  de        6/8                           0/4                            50.0%     0.20 s               0.27 s
```

