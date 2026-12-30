"""Contact sheets, key frames and the sound of a recording, with ffmpeg and nothing else.

Run it through media.sh.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from statistics import StatisticsError, correlation

WEBP = ["-c:v", "libwebp", "-quality", "80"]
GRID_WIDTH, GRID_HEIGHT = 96, 60
CELLS = GRID_WIDTH * GRID_HEIGHT
CELL_DELTA = 6
RESTLESS_WINDOW = 20
RESTLESS_SHARE = 0.3
SCROLL_SECONDS = 3
SHEET_TILES = 24
MAX_TILE_STEP = 60.0
SAMPLE_RATE = 16000
FRAME_WIDTH = 2000
SAME_LOUDNESS = 0.95
# a recorder may store a frame only when the screen changes, so hold each one
# until the next: a plain seek would return the frame that comes after
HOLD_FRAMES = "tpad=stop=-1:stop_mode=clone"
WORKERS = 4


@dataclass(frozen=True)
class Probe:
    duration: float
    has_video: bool
    audio_channels: list[int]


def probe(path: Path) -> Probe:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,channels:stream_disposition=attached_pic",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(out.stdout)
    streams = data.get("streams", [])
    # the cover picture of an mp3 is listed as a video stream too
    has_video = any(
        stream.get("codec_type") == "video" and not stream["disposition"]["attached_pic"] for stream in streams
    )
    channels = [stream["channels"] for stream in streams if stream.get("codec_type") == "audio"]
    return Probe(float(data["format"]["duration"]), has_video, channels)


def extract_audio(source: Path, dest: Path, start: float, duration: float | None) -> None:
    """The sound at 16 kHz: a single stereo track keeps its two channels, everything else is mixed into one."""
    channels = probe(source).audio_channels
    tracks = len(channels)
    if not tracks:
        sys.exit(f"{source} has no audio stream")
    # silence goes into the holes and before a late start, or every later time would shift
    filled = "".join(f"[0:a:{track}]aresample=async=1:first_pts=0[a{track}];" for track in range(tracks))
    mixed = "".join(f"[a{track}]" for track in range(tracks))
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(start),
            *(["-t", str(duration)] if duration else []),
            "-i",
            str(source),
            "-filter_complex",
            f"{filled}{mixed}amix=inputs={tracks}:normalize=0,volume=1/{tracks}[out]",
            "-map",
            "[out]",
            "-ac",
            "2" if channels == [2] else "1",
            "-ar",
            str(SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(dest),
            "-y",
        ],
        check=True,
    )


def same_sound(left: list[float], right: list[float]) -> bool:
    """Whether two channels get loud and quiet together, so they are copies and not two microphones."""
    try:
        return correlation(left, right) > SAME_LOUDNESS
    except StatisticsError:
        return False


def stamp(seconds: float) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def seconds_of(value: str) -> float:
    """Seconds from "950", "15:50" or "00:15:50"."""
    seconds = 0.0
    for part in value.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def at_most(width: int) -> str:
    return f"scale='min({width},iw)':-2"


def grab(video: Path, second: float, dest: Path, vfilter: str) -> None:
    """Save the picture that was on screen at that second."""
    # seeking before -i decodes one frame instead of the whole file, which
    # matters on recordings of several gigabytes
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-noaccurate_seek",
            "-ss",
            str(second),
            "-i",
            str(video),
            "-map",
            "0:V:0",
            "-frames:v",
            "1",
            "-vf",
            f"{HOLD_FRAMES},fps=25:start_time=0,{vfilter}",
            *WEBP,
            str(dest),
            "-y",
        ],
        check=True,
    )


def key_packets_every_second(video: Path) -> bool:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "V:0",
            "-read_intervals",
            "%+60",
            "-show_entries",
            "packet=pts_time,flags",
            "-of",
            "csv=p=0",
            str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    rows = [line.split(",") for line in out.stdout.splitlines()]
    times = sorted(float(row[0]) for row in rows if row[0] != "N/A")
    keys = sorted(float(row[0]) for row in rows if row[0] != "N/A" and "K" in row[1])
    return bool(keys) and all(later - earlier <= 1.5 for earlier, later in pairwise([*keys, times[-1]]))


def scan_part(video: Path, start: int, length: int, only_keys: bool) -> list[bytes]:
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            *(["-skip_frame", "nokey"] if only_keys else []),
            "-noaccurate_seek",
            "-ss",
            str(start),
            "-i",
            str(video),
            "-map",
            "0:V:0",
            "-frames:v",
            str(length),
            "-vf",
            f"{HOLD_FRAMES},fps=1:start_time=0,scale={GRID_WIDTH}:{GRID_HEIGHT}:flags=area,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        check=True,
        capture_output=True,
    )
    return [result.stdout[first : first + CELLS] for first in range(0, len(result.stdout), CELLS)]


def scan(video: Path, duration: float) -> list[bytes]:
    """One small gray picture per second of the video."""
    seconds = max(1, math.ceil(duration))
    length = max(1, -(-seconds // WORKERS))
    only_keys = key_packets_every_second(video)
    with ThreadPoolExecutor(WORKERS) as pool:
        parts = pool.map(
            lambda start: scan_part(video, start, min(length, seconds - start), only_keys),
            range(0, seconds, length),
        )
        return [grid for part in parts for grid in part]


def changed_cells(first: bytes, second: bytes) -> set[int]:
    return {cell for cell, (a, b) in enumerate(zip(first, second, strict=True)) if abs(a - b) > CELL_DELTA}


def pick_screens(grids: list[bytes], min_change: float) -> tuple[list[int], list[tuple[int, int]]]:
    """Seconds where a new screen has settled, and stretches scrolled through without a stop.

    Cells that keep changing around a moment (a camera, a playing video) are
    left out, so nobody has to say where they are.
    """
    enough = min_change / 100 * CELLS
    moves = [changed_cells(first, second) for first, second in pairwise(grids)] + [set()]
    kept: list[int] = []
    moving: list[int] = []
    for second, grid in enumerate(grids):
        around = moves[max(0, second - RESTLESS_WINDOW) : second + RESTLESS_WINDOW + 1]
        counts = Counter(cell for move in around for cell in move)
        restless = {cell for cell, count in counts.items() if count > RESTLESS_SHARE * len(around)}
        if len(moves[second] - restless) > enough:
            moving.append(second)
        elif not kept or len(changed_cells(grids[kept[-1]], grid) - restless) > enough:
            kept.append(second)

    scrolled: list[tuple[int, int]] = []
    for second in moving:
        if scrolled and second - scrolled[-1][1] == 1:
            scrolled[-1] = (scrolled[-1][0], second)
        else:
            scrolled.append((second, second))
    return kept, [(first, last) for first, last in scrolled if last - first + 1 >= SCROLL_SECONDS]


def contact_sheets(args: argparse.Namespace) -> None:
    info = probe(args.video)
    if not info.has_video:
        sys.exit(f"{args.video} has no video stream")
    args.out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as scratch:
        tiles = Path(scratch)
        every = args.every or min(MAX_TILE_STEP, info.duration / SHEET_TILES)
        moments = [every * (index + 0.5) for index in range(max(1, round(info.duration / every)))]

        def save(tile: tuple[int, float]) -> None:
            grab(args.video, tile[1], tiles / f"{tile[0]:04d}.webp", f"scale={args.tile_width}:-2")

        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(save, enumerate(moments)))

        per_sheet = args.columns * args.rows
        for number, first in enumerate(range(0, len(moments), per_sheet), start=1):
            sheet = args.out / f"contact-sheet-{number}.webp"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-start_number",
                    str(first),
                    "-i",
                    str(tiles / "%04d.webp"),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"tile={args.columns}x{args.rows}:margin=4:padding=4:color=white",
                    *WEBP,
                    str(sheet),
                    "-y",
                ],
                check=True,
            )
            last = min(first + per_sheet, len(moments)) - 1
            print(f"{sheet}: {stamp(moments[first])} - {stamp(moments[last])}", flush=True)


def key_frames(args: argparse.Namespace) -> None:
    info = probe(args.video)
    if not info.has_video:
        sys.exit(f"{args.video} has no video stream")
    args.out.mkdir(parents=True, exist_ok=True)

    seconds, scrolled = pick_screens(scan(args.video, info.duration), args.min_change)
    vfilter = at_most(args.width)

    def save(second: int) -> None:
        # fps rounds to the nearest second, so a grid shows the screen as it was half a second later
        grab(args.video, second + 0.45, args.out / f"{stamp(second).replace(':', '-')}.webp", vfilter)

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(save, seconds))
    print(f"{len(seconds)} key frames in {args.out}", flush=True)
    for first, last in scrolled:
        print(f"scrolled through without a stop: {stamp(first)} - {stamp(last)}", flush=True)


def single_frames(args: argparse.Namespace) -> None:
    if not probe(args.video).has_video:
        sys.exit(f"{args.video} has no video stream")
    args.out.mkdir(parents=True, exist_ok=True)
    crop = f"crop={args.crop}," if args.crop else ""
    for second in args.at:
        frame = args.out / f"{stamp(second).replace(':', '-')}.webp"
        grab(args.video, second, frame, crop + at_most(args.width))
        print(frame, flush=True)


def input_file(value: str) -> Path:
    # ffmpeg takes a bare "10:30 call.mp4" for a protocol, and "-call.mp4" for an option
    return Path(value).resolve()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="media.sh", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    sheets = commands.add_parser("contact-sheet", help="one tile per interval, tiled into sheets")
    sheets.add_argument("video", type=input_file)
    sheets.add_argument("out", type=Path, help="folder for contact-sheet-N.webp")
    sheets.add_argument(
        "--every", type=float, help="seconds between tiles; by default 60, less for a video under 24 minutes"
    )
    sheets.add_argument("--columns", type=int, default=4)
    sheets.add_argument("--rows", type=int, default=6)
    sheets.add_argument("--tile-width", type=int, default=560)
    sheets.set_defaults(handler=contact_sheets)

    frames = commands.add_parser("key-frames", help="one full frame per new screen")
    frames.add_argument("video", type=input_file)
    frames.add_argument("out", type=Path, help="folder for HH-MM-SS.webp")
    frames.add_argument(
        "--min-change", type=float, default=3.0, help="percent of the screen that must change to make a new one"
    )
    frames.add_argument("--width", type=int, default=FRAME_WIDTH, help="max width of a saved frame")
    frames.set_defaults(handler=key_frames)

    single = commands.add_parser("frame", help="the screen at the given times")
    single.add_argument("video", type=input_file)
    single.add_argument("out", type=Path, help="folder for HH-MM-SS.webp")
    single.add_argument("at", type=seconds_of, nargs="+", help="950, 15:50 or 00:15:50")
    single.add_argument("--crop", help="width:height:left:top in pixels of the video")
    single.add_argument("--width", type=int, default=FRAME_WIDTH, help="max width of a saved frame")
    single.set_defaults(handler=single_frames)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
