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

import cohere
import numpy as np
import tinyasr
from greek import keep_final_sigma, show_unknown_as_sigma
from media import SAMPLE_RATE, extract_audio, input_file, same_sound, stamp
from repair import repair, windows
from speakers import Speaker, Turn, Word, split_by_speaker, summarize

PARAKEET = "parakeet-ultra"
TINYASR = "tinyasr"
COHERE = "cohere"
DIARIZER = "nvidia/Nemotron-3-Diarization"
LOUDNESS_STEP = SAMPLE_RATE // 10


def read_wav(audio: Path) -> np.ndarray:
    # faster-whisper would otherwise decode the path through PyAV, whose 19.x
    # release dropped the metadata_errors argument it passes
    with wave.open(str(audio)) as handle:
        if (handle.getsampwidth(), handle.getframerate()) != (2, SAMPLE_RATE):
            raise ValueError(f"{audio} is not 16 kHz 16-bit PCM")
        frames = handle.readframes(handle.getnframes())
        channels = np.frombuffer(frames, dtype=np.int16).reshape(-1, handle.getnchannels())
    return to_mono(channels.astype(np.float32) / 32768.0)


def to_mono(channels: np.ndarray) -> np.ndarray:
    """One channel when both carry the same sound, a mix when they do not.

    Call apps widen the stereo by shifting the phase of one channel, and the
    sum of the two smears the speech.
    """
    steps = len(channels) // LOUDNESS_STEP
    blocks = channels[: steps * LOUDNESS_STEP].reshape(steps, LOUDNESS_STEP, channels.shape[1])
    loudness = np.sqrt((blocks**2).mean(axis=1)).T.tolist()
    if len(loudness) == 2 and same_sound(*loudness):
        return channels[:, 0].copy()
    return channels.mean(axis=1)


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


def transcribe(args: argparse.Namespace) -> list[Speaker]:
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
    elif args.model == COHERE:
        phrases = list(cohere.recognize(samples, turns, args.language))
    else:
        phrases = list(whisper(samples, args.model, args.language))
    lines = split_by_speaker(phrases, turns)
    speakers = summarize(lines, args.start)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as out:
        for line in lines:
            label = f"Speaker {line.speaker}: " if len(speakers) > 1 else ""
            out.write(f"[{stamp(args.start + line.start)}] {label}{line.text}\n")
    print(f"{args.out} in {time.time() - started:.0f}s", flush=True)
    if not lines:
        print("no speech found", flush=True)
    for speaker in speakers:
        moments = ", ".join(stamp(moment) for moment in speaker.moments)
        print(f"Speaker {speaker.number}: talks for {stamp(speaker.seconds)}, longest lines at {moments}", flush=True)
    return speakers


def build_parser(prog: str, out_help: str, description: str | None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument("source", type=input_file, help="video or audio file")
    parser.add_argument("out", type=Path, help=out_help)
    parser.add_argument(
        "--model",
        default=PARAKEET,
        help=f"{PARAKEET} for 25 European languages; one language at a time: {COHERE} for 14, {TINYASR} for over 70; or a whisper model: large-v3-turbo, large-v3",
    )
    parser.add_argument(
        "--language",
        type=str.lower,
        help="ISO code such as el or ja; needed for cohere and tinyasr, detected by whisper when omitted",
    )
    parser.add_argument("--start", type=float, default=0.0, help="second to start from")
    parser.add_argument("--duration", type=float, help="seconds to transcribe")
    return parser


def parse_args(
    prog: str = "media.sh transcribe", out_help: str = "transcript file to write", description: str | None = __doc__
) -> argparse.Namespace:
    parser = build_parser(prog, out_help, description)
    args = parser.parse_args()
    if args.model == PARAKEET and args.language:
        parser.error(f"{PARAKEET} detects the language itself; --language is for the other models")
    if args.model in (COHERE, TINYASR) and not args.language:
        parser.error(f"{args.model} needs --language")
    if args.model == COHERE and args.language not in cohere.LANGUAGES:
        parser.error(f"{COHERE} has no language {args.language}; it has {' '.join(cohere.LANGUAGES)}")
    if args.model == TINYASR and tinyasr.pack_of(args.language) is None:
        parser.error(f"{TINYASR} has no language {args.language}; it has {' '.join(tinyasr.languages())}")
    return args


if __name__ == "__main__":
    transcribe(parse_args())
