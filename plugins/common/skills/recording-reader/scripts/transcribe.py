"""Speech of a video or audio file to "[HH:MM:SS] Speaker N: text" lines.

Run it through media.sh, which keeps the virtualenv and the models in one
cache folder.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import time
import wave
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import tinyasr
from greek import keep_final_sigma, show_unknown_as_sigma
from media import SAMPLE_RATE, extract_audio, input_file, stamp
from repair import repair, windows
from speakers import Turn, Word, split_by_speaker, summarize

PARAKEET = "parakeet-ultra"
TINYASR = "tinyasr"
DIARIZER = "nvidia/Nemotron-3-Diarization"


def read_wav(audio: Path) -> np.ndarray:
    # faster-whisper would otherwise decode the path through PyAV, whose 19.x
    # release dropped the metadata_errors argument it passes
    with wave.open(str(audio)) as handle:
        if (handle.getnchannels(), handle.getsampwidth(), handle.getframerate()) != (1, 2, SAMPLE_RATE):
            raise ValueError(f"{audio} is not 16 kHz mono 16-bit PCM")
        frames = handle.readframes(handle.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def find_turns(samples: np.ndarray) -> list[Turn]:
    import torch
    from transformers import AutoModelForAudioFrameClassification, AutoProcessor

    processor = AutoProcessor.from_pretrained(DIARIZER)
    model = AutoModelForAudioFrameClassification.from_pretrained(DIARIZER)
    inputs = processor(samples, sampling_rate=SAMPLE_RATE)
    with torch.inference_mode():
        logits = model(**inputs).logits
    found = processor.extract_speaker_dict(logits, inputs.attention_mask)[0]
    return [Turn(turn["Start"], turn["End"], turn["Speaker"]) for turn in found]


def parakeet(samples: np.ndarray, turns: list[Turn]) -> list[list[Word]]:
    # photon posts usage reports with the hostname to api.moondream.ai every
    # minute and has no switch for it; a dead address keeps them local
    os.environ["MOONDREAM_API_BASE_URL"] = "http://127.0.0.1:9"
    logging.getLogger("kestrel").setLevel(logging.ERROR)
    import moondream as md

    show_unknown_as_sigma()
    with md.photon(f"moondream/{PARAKEET}", device="cpu") as asr:

        def hear(start: float, end: float) -> list[list[Word]]:
            piece = samples[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)]
            result = asr.transcribe(audio=piece, sample_rate=SAMPLE_RATE, timestamps="word")
            phrases = [
                [
                    Word(start + word["start"], start + word["end"], f" {text}")
                    for word in seg.get("words", [])
                    if (text := keep_final_sigma(word["word"]).strip())
                ]
                for seg in result["segments"]
            ]
            return [phrase for phrase in phrases if phrase]

        seconds = len(samples) / SAMPLE_RATE
        phrases = hear(0, seconds)
        for window in windows(turns, seconds):
            phrases = repair(phrases, window, [word for phrase in hear(*window) for word in phrase])
    return phrases


def whisper(samples: np.ndarray, model_name: str, language: str | None) -> Iterator[list[Word]]:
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
        word_timestamps=True,
    )
    if language is None:
        print(f"detected language: {info.language} ({info.language_probability:.0%})", flush=True)
    for seg in segments:
        yield [Word(word.start, word.end, word.word) for word in seg.words]


def transcribe(args: argparse.Namespace) -> None:
    started = time.time()
    with tempfile.TemporaryDirectory() as scratch:
        audio = Path(scratch) / "audio.wav"
        extract_audio(args.source, audio, args.start, args.duration)
        samples = read_wav(audio)
    if not samples.size:
        sys.exit(f"{args.source} has no sound after second {args.start:g}")

    turns = find_turns(samples)
    if args.model == PARAKEET:
        phrases = parakeet(samples, turns)
    elif args.model == TINYASR:
        phrases = list(tinyasr.recognize(samples, args.language, Path(os.environ["HF_HOME"])))
    else:
        phrases = list(whisper(samples, args.model, args.language))
    lines = split_by_speaker(phrases, turns)
    speakers = summarize(lines)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as out:
        for line in lines:
            label = f"Speaker {line.speaker}: " if len(speakers) > 1 else ""
            out.write(f"[{stamp(args.start + line.start)}] {label}{line.text}\n")
    print(f"{args.out} in {time.time() - started:.0f}s", flush=True)
    if not lines:
        print("no speech found", flush=True)
    for speaker in speakers:
        moments = ", ".join(stamp(args.start + moment) for moment in speaker.moments)
        print(f"Speaker {speaker.number}: talks for {stamp(speaker.seconds)}, longest lines at {moments}", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="media.sh transcribe", description=__doc__)
    parser.add_argument("source", type=input_file, help="video or audio file")
    parser.add_argument("out", type=Path, help="transcript file to write")
    parser.add_argument(
        "--model",
        default=PARAKEET,
        help=f"{PARAKEET} for 25 European languages, {TINYASR} for over 70 languages one at a time, or a whisper model: large-v3-turbo, large-v3",
    )
    parser.add_argument(
        "--language", help="ISO code such as el or ja; needed for tinyasr, detected by whisper when omitted"
    )
    parser.add_argument("--start", type=float, default=0.0, help="second to start from")
    parser.add_argument("--duration", type=float, help="seconds to transcribe")
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.model == PARAKEET and args.language:
        parser.error(f"{PARAKEET} detects the language itself; --language needs {TINYASR} or a whisper model")
    if args.model == TINYASR and not args.language:
        parser.error(f"{TINYASR} needs --language")
    if args.model == TINYASR and tinyasr.pack_of(args.language) is None:
        parser.error(f"{TINYASR} has no language {args.language}; it has {' '.join(tinyasr.languages())}")
    return args


if __name__ == "__main__":
    transcribe(parse_args())
