# Test recordings for recording-reader

A small set of recordings with the right text next to each. Use it to check a
new speech model or a change in the skill before it goes in.

    cd benchmarks/recording-reader
    python bench.py --label before --sets ru-read,en-read,en-meeting
    python bench.py --label new --model <model> --sets en-read,en-meeting
    python bench.py --compare before new

`bench.py` runs the real skill from start to finish, so a new model has to be
wired into `scripts/transcribe.py` first. Set `RECORDING_READER_CACHE` to use
models that are already downloaded. Name only sets in languages the model
knows. The 12 sets that `parakeet-ultra` knows take it about 15 minutes.

`sets.json` says what each set is and where it came from. The recordings
themselves are in `data/`, which is not in git: some are private, and all
together they take about 75 MB. Keep a copy, there is no script that builds
them again.

To add a set, put `data/<name>.flac` (16 kHz) and `data/<name>.txt` there and
describe it in `sets.json`. Add one only for a case the others do not cover.

The numbers and the decisions made from them go to `references/decisions.md` in
the skill.
