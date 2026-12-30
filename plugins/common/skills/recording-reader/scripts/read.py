"""Everything a recording has to say, in one folder: transcript, contact sheets, key frames, a look at every speaker.

Run it through media.sh.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import media
from speakers import Speaker
from transcribe import parse_args, transcribe


def save_speakers(video: Path, out: Path, speakers: list[Speaker]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for speaker in speakers:
        for moment in speaker.moments:
            name = f"speaker-{speaker.number}-{media.stamp(moment).replace(':', '-')}.webp"
            media.grab(video, moment, out / name, media.at_most(media.FRAME_WIDTH))
    print(f"frames with every speaker talking in {out}", flush=True)


def read(args: argparse.Namespace) -> None:
    folder = args.out
    args.out = folder / "transcript.txt"
    if not media.probe(args.source).has_video:
        transcribe(args)
        return
    pictures = [
        ["contact-sheet", str(args.source), str(folder)],
        ["key-frames", str(args.source), str(folder / "frames")],
    ]
    with ThreadPoolExecutor() as pool:
        jobs = [pool.submit(media.main, command) for command in pictures]
        speakers = transcribe(args)
        if len(speakers) > 1:
            save_speakers(args.source, folder / "speakers", speakers)
        for job in jobs:
            job.result()


if __name__ == "__main__":
    read(parse_args(prog="media.sh read", out_help="folder for everything", description=__doc__))
