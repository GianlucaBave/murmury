# Conversational calls

Each `fixtures/call-*.json` is one two-person call about the Lumo L2.
Pass its path to `evals.skip.load`. The first turn has empty context.
Every other turn carries only the preceding utterance, even if the same
speaker keeps talking. Speaker IDs restart at each call.

| Language | Calls | Turns | Answer | Skip |
| --- | ---: | ---: | ---: | ---: |
| Italian | 4 | 60 | 15 | 45 |
| German | 4 | 60 | 15 | 45 |
| English | 4 | 60 | 16 | 44 |

Label the speaker's intent. Reading a question from a slide is a skip.
A cut-off request can need an answer, even without a question mark.
An audio check counts as an answer only if the turn also asks about the lamp.
The numbered key in the tests records a cue and a supporting passage for
each answer. Recheck meaning by hand when editing a turn.

Each call includes a turn of at least 50 words. In each language, some
long turns ask about the lamp mid-thought and carry on afterwards. Others
are uninterrupted descriptions or figures that need no answer.

Run all calls with a local model and compare results by language:

```sh
uv run python -m evals.skip --calls --model gemma3:12b
```

## English audio

From the repository root, preview the prompts without downloading weights:

```sh
python3 evals/render_calls.py --dry-run ../murmury-audio
```

To synthesize, use the script's isolated dependencies. The first run downloads
[Nari Labs Dia 1.6B 0626](https://huggingface.co/nari-labs/Dia-1.6B-0626)
(Apache-2.0). Prefer a CUDA machine. CPU generation can be slow.

```sh
uv run --no-project evals/render_calls.py ../murmury-audio
```

Each WAV contains three turns. The suffix is the one-based first turn.
The default uses seed 223 except for seven selected takes listed in
`render_calls.py`. Use `--dry-run` to inspect each seed and prompt, or
`--seed` to override all seeds. For counter-07, grant-10 and move-13,
the renderer omits repeated speaker tags and any laughter cues to avoid
distortion. The labelled fixture turns stay unchanged. The archive manifest
records the generation prompt in `text` and the original in `source_text`.
Output can vary across hardware and PyTorch versions. Voices can drift between clips. Listen for dropped
words, cut-off audio and speaker swaps before sharing a download link.
Keep the audio outside Git. The scripts simulate interruptions in text,
without mixing background noise or overlapping tracks.

Italian and German remain text-only pending agreement on
[Qwen3-TTS 0.6B CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice)
(Apache-2.0), which supports both languages.
