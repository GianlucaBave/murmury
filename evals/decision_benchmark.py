"""Benchmark Laya-MLX against a labelled local question-detection set.

Run on Apple Silicon: uv run python -m evals.decision_benchmark
The script reports the Mac chip, memory, confusion counts and latency. It deliberately
does not claim measured accuracy until run on the target hardware.
"""
from __future__ import annotations

import json
import platform
import statistics
import subprocess
import time
from pathlib import Path

from copilot.decision import LayaDecisionModel

NON_QUESTIONS = [
    "Thanks everyone, let's get started.",
    "Good morning, everyone.",
    "I will share the slides now.",
    "That sounds good.",
    "Let's move to the next topic.",
    "I agree with that approach.",
    "The report is ready.",
    "We can discuss this later.",
    "Thanks for the update.",
    "I have nothing else to add.",
    "The meeting starts at ten.",
    "Let's take a short break.",
    "I will send the file after the call.",
    "That is an interesting point.",
    "We finished the first milestone.",
    "The numbers look better this quarter.",
    "I can see your screen.",
    "Please hold on for a moment.",
    "Welcome, everyone.",
    "I think we are ready.",
    "The next slide covers hiring.",
    "We should begin now.",
    "That is all from my side.",
    "I will come back to this later.",
    "The customer joined the call.",
    "We are five minutes ahead.",
    "I have shared the document.",
    "Let's wrap up this section.",
    "Thanks for joining today.",
    "The audio is working now.",
]

QUESTIONS = [
    "What caused the September shortfall?",
    "Could you explain why those renewals moved into October?",
    "How much runway do we have at the current burn rate?",
    "What is the plan for Q4 hiring?",
    "Can you walk me through the net revenue retention figure?",
    "Why did gross margin improve?",
    "Would you share the pipeline coverage target?",
    "What happens if sales hiring remains paused?",
    "Could you clarify whether either customer was lost?",
    "How are we planning to improve SMB renewals?",
]


def main():
    model = LayaDecisionModel()
    document_context = (Path(__file__).parents[1] / "docs" / "demo" / "q3-review.md").read_text(encoding="utf-8")
    questions = QUESTIONS
    non_questions = NON_QUESTIONS
    latencies = []
    rows = []
    for label, lines in (("question", questions), ("non_question", non_questions)):
        for line in lines:
            started = time.perf_counter()
            decision = model.predict(line, document_context)
            elapsed = (time.perf_counter() - started) * 1000
            latencies.append(elapsed)
            kept = decision.is_question and decision.probability >= model.threshold
            rows.append({"label": label, "line": line, "kept": kept,
                         "p_question": decision.probability, "ms": round(elapsed, 3)})
    tp = sum(r["label"] == "question" and r["kept"] for r in rows)
    fn = len(questions) - tp
    tn = sum(r["label"] == "non_question" and not r["kept"] for r in rows)
    fp = len(non_questions) - tn
    memory = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True, text=True)
    ram_gb = round(int(memory.stdout.strip()) / (1024 ** 3), 1) if memory.returncode == 0 else None
    print(json.dumps({
        "chip": platform.processor() or platform.machine(),
        "mac": platform.mac_ver()[0],
        "memory_gb": ram_gb,
        "model": model.model_id,
        "questions_kept": tp,
        "real_questions_total": len(questions),
        "non_questions_skipped": tn,
        "non_questions_total": len(non_questions),
        "false_positives": fp,
        "false_negatives": fn,
        "mean_decision_ms": round(statistics.mean(latencies), 3),
        "median_decision_ms": round(statistics.median(latencies), 3),
        "results": rows,
    }, indent=2))


if __name__ == "__main__":
    main()
