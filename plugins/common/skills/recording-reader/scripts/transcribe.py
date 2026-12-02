"""Speech of a video or audio file to "[HH:MM:SS] text" lines.

Run it through media.sh, which keeps the virtualenv and the models in one
cache folder.
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import tempfile
import time
import wave
from collections.abc import Iterator
from pathlib import Path

import numpy as np
from media import stamp

SAMPLE_RATE = 16000
PARAKEET = "parakeet-ultra"


def extract_audio(source: Path, dest: Path, start: float, duration: float | None) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(start),
            "-i",
            str(source),
            *(["-t", str(duration)] if duration else []),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(dest),
            "-y",
        ],
        check=True,
    )


def read_wav(audio: Path) -> np.ndarray:
    # faster-whisper would otherwise decode the path through PyAV, whose 19.x
    # release dropped the metadata_errors argument it passes
    with wave.open(str(audio)) as handle:
        if (handle.getnchannels(), handle.getsampwidth(), handle.getframerate()) != (1, 2, SAMPLE_RATE):
            raise ValueError(f"{audio} is not 16 kHz mono 16-bit PCM")
        frames = handle.readframes(handle.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def parakeet(samples: np.ndarray) -> Iterator[tuple[float, str]]:
    # photon posts usage reports with the hostname to api.moondream.ai every
    # minute and has no switch for it; a dead address keeps them local
    os.environ["MOONDREAM_API_BASE_URL"] = "http://127.0.0.1:9"
    logging.getLogger("kestrel").setLevel(logging.ERROR)
    import moondream as md

    with md.photon(f"moondream/{PARAKEET}", device="cpu") as asr:
        result = asr.transcribe(audio=samples, sample_rate=SAMPLE_RATE, timestamps="segment")
    for seg in result["segments"]:
        yield seg["start"], seg["text"]


def whisper(samples: np.ndarray, model_name: str, language: str | None) -> Iterator[tuple[float, str]]:
    from faster_whisper import BatchedInferencePipeline, WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    # the batched pipeline has its own VAD; vad_filter=True on plain
    # transcribe() turns the output into repeated hallucinated lines
    segments, info = BatchedInferencePipeline(model=model).transcribe(
        samples,
        language=language,
        batch_size=4,
        beam_size=5,
        condition_on_previous_text=False,
    )
    if language is None:
        print(f"detected language: {info.language} ({info.language_probability:.0%})", flush=True)
    for seg in segments:
        yield seg.start, seg.text


def transcribe(args: argparse.Namespace) -> None:
    started = time.time()
    with tempfile.TemporaryDirectory() as scratch:
        audio = Path(scratch) / "audio.wav"
        extract_audio(args.source, audio, args.start, args.duration)
        samples = read_wav(audio)

    if args.model == PARAKEET:
        phrases = parakeet(samples)
    else:
        phrases = whisper(samples, args.model, args.language)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as out:
        for start, text in phrases:
            out.write(f"[{stamp(args.start + start)}] {text.strip()}\n")
            out.flush()
    print(f"{args.out} in {time.time() - started:.0f}s", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="media.sh transcribe", description=__doc__)
    parser.add_argument("source", type=Path, help="video or audio file")
    parser.add_argument("out", type=Path, help="transcript file to write")
    parser.add_argument(
        "--model",
        default=PARAKEET,
        help=f"{PARAKEET} for 25 European languages, or a whisper model: large-v3-turbo, large-v3",
    )
    parser.add_argument("--language", help="whisper only: ISO code such as en or ru; detected when omitted")
    parser.add_argument("--start", type=float, default=0.0, help="second to start from")
    parser.add_argument("--duration", type=float, help="seconds to transcribe")
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.model == PARAKEET and args.language:
        parser.error(f"{PARAKEET} detects the language itself; --language needs a whisper model")
    return args


if __name__ == "__main__":
    transcribe(parse_args())
