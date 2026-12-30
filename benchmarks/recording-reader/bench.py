"""Runs the recording-reader skill on the test recordings and counts its mistakes.

    python bench.py --label parakeet
    python bench.py --label tinyasr --model tinyasr --sets el-read,el-dialogue
    python bench.py --compare parakeet tinyasr

Every set is data/<set>.flac with the right text in data/<set>.txt, described
in sets.json. The transcripts and the numbers of a run stay in
data/runs/<label>/. Lower is better: the number is the share of wrong, lost
and invented words, or of characters in languages without spaces.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
RUNS = DATA / "runs"
SKILL = HERE.parents[1] / "plugins/common/skills/recording-reader/scripts/media.sh"
WITHOUT_SPACES = {"ja", "zh"}
HESITATIONS = {"um", "uh", "hmm", "mm", "mmhmm", "eh", "er", "ah", "oh"}
LABEL = re.compile(r"^\[[\d:]+\] (?:Speaker \d+: )?", re.MULTILINE)
SKIPPED_MARKS = "'’-"
NEEDS_LANGUAGE = ("cohere", "tinyasr")


def words_of(text: str, language: str | None) -> list[str]:
    plain = "".join(
        char if unicodedata.category(char)[0] in "LNM" else "" if char in SKIPPED_MARKS else " "
        for char in unicodedata.normalize("NFKC", text).lower().replace("ё", "е")
    )
    if language in WITHOUT_SPACES:
        return [char for char in plain if not char.isspace()]
    return [word for word in plain.split() if word not in HESITATIONS]


def mistakes(expected: list[str], heard: list[str]) -> int:
    row = list(range(len(heard) + 1))
    for number, right in enumerate(expected, start=1):
        above, row[0] = row[0], number
        for index, word in enumerate(heard, start=1):
            above, row[index] = row[index], min(row[index] + 1, row[index - 1] + 1, above + (word != right))
    return row[-1]


def error_rate(name: str, transcript: str, language: str | None) -> float:
    expected = words_of((DATA / f"{name}.txt").read_text(), language)
    return mistakes(expected, words_of(LABEL.sub("", transcript), language)) / len(expected)


def run(label: str, names: list[str], model: str | None, sets: dict[str, dict[str, str]]) -> None:
    out = RUNS / label
    out.mkdir(parents=True, exist_ok=True)
    saved = out / "result.json"
    result = json.loads(saved.read_text()) if saved.exists() else {}
    for name in names:
        language = sets[name]["language"]
        if model in NEEDS_LANGUAGE and language is None:
            print(f"{name:16} skipped: {model} takes one language", flush=True)
            continue
        transcript = out / f"{name}.txt"
        options = ["--model", model] if model else []
        if model and language:
            options += ["--language", language]
        started = time.time()
        done = subprocess.run(
            [str(SKILL), "transcribe", str(DATA / f"{name}.flac"), str(transcript), *options],
            check=False,
            capture_output=True,
            text=True,
        )
        if done.returncode:
            print(f"{name:16} failed: {done.stderr.strip().splitlines()[-1]}", flush=True)
            continue
        errors = error_rate(name, transcript.read_text(), language)
        result[name] = {"errors": round(errors, 4), "seconds": round(time.time() - started)}
        saved.write_text(json.dumps(result, indent=2) + "\n")
        print(f"{name:16} {errors:6.1%} {result[name]['seconds']:5} s", flush=True)


def compare(labels: list[str], names: list[str]) -> None:
    results = {label: json.loads((RUNS / label / "result.json").read_text()) for label in labels}
    print(" " * 16, *(f"{label:>16}" for label in labels))
    for name in names:
        cells = [f"{found[name]['errors']:.1%}" if name in found else "-" for found in results.values()]
        print(f"{name:16}", *(f"{cell:>16}" for cell in cells))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", help="name of the run")
    parser.add_argument("--model", help="as in media.sh transcribe; the skill's default when omitted")
    parser.add_argument("--sets", help="comma-separated; all when omitted")
    parser.add_argument("--compare", nargs="+", metavar="LABEL", help="print saved runs side by side")
    args = parser.parse_args()
    if not DATA.exists():
        sys.exit(f"no test recordings in {DATA}: they are not in git, see README.md")
    sets = json.loads((HERE / "sets.json").read_text())
    names = args.sets.split(",") if args.sets else list(sets)
    if args.compare:
        compare(args.compare, names)
    elif args.label:
        run(args.label, names, args.model, sets)
    else:
        parser.error("give --label to run or --compare to look at saved runs")


if __name__ == "__main__":
    main()
