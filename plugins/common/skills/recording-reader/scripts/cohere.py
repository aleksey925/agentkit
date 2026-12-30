"""Cohere Transcribe 2 Nano: 14 languages, Greek among them, no Russian. https://huggingface.co/CohereLabs"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from media import SAMPLE_RATE
from speakers import Turn, Word
from tinyasr import phrases

if TYPE_CHECKING:
    import numpy as np

MODEL = "CohereLabs/cohere-transcribe-2.0-nano"
LANGUAGES = ["ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"]
WITHOUT_SPACES = {"ja", "zh"}
LONGEST_PIECE = 30.0
BATCH = 4


def cut_at_pauses(turns: list[Turn], seconds: float) -> list[tuple[float, float]]:
    """The whole recording in pieces the model can take, cut in the last pause that fits."""
    pauses: list[float] = []
    heard = 0.0
    for turn in sorted(turns, key=lambda turn: turn.start):
        if turn.start > heard:
            pauses.append((heard + turn.start) / 2)
        heard = max(heard, turn.end)
    pieces: list[tuple[float, float]] = []
    start = 0.0
    while seconds - start > LONGEST_PIECE:
        end = max((pause for pause in pauses if start < pause <= start + LONGEST_PIECE), default=start + LONGEST_PIECE)
        pieces.append((start, end))
        start = end
    return [*pieces, (start, seconds)]


def timed_words(text: str, chunks: list[dict[str, Any]]) -> list[tuple[str, tuple[float, float]]]:
    """The aligner leaves out rare Chinese characters and lone punctuation: give them to the word before."""
    begins: list[int] = []
    end = 0
    for chunk in chunks:
        begins.append(max(text.find(chunk["text"], end), end))
        end = begins[-1] + len(chunk["text"])
    edges = pairwise([0, *begins[1:], len(text)])
    return [(text[begin:end].strip(), chunk["timestamp"]) for chunk, (begin, end) in zip(chunks, edges, strict=False)]


def recognize(samples: np.ndarray, turns: list[Turn], language: str | None) -> Iterator[list[Word]]:
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    processor = AutoProcessor.from_pretrained(MODEL)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(MODEL, dtype=torch.float32)
    pieces = cut_at_pauses(turns, len(samples) / SAMPLE_RATE)
    words = []
    for first in range(0, len(pieces), BATCH):
        batch = pieces[first : first + BATCH]
        audio = [samples[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)] for start, end in batch]
        inputs = processor.apply_transcription_request(audio, language=language)
        with torch.inference_mode():
            outputs = model.generate(**inputs, return_alignment_logits=True)
        texts = processor.decode(outputs.sequences, skip_special_tokens=True)
        timed = processor.align_word_timestamps(
            texts, outputs.alignment_logits, inputs["attention_mask"], language=language
        )
        for (start, _), text, found in zip(batch, texts, timed, strict=True):
            for word, (begin, end) in timed_words(text, found["chunks"]):
                words.append(
                    {"text": word, "start": start + begin, "end": start + end, "join": language in WITHOUT_SPACES}
                )
    yield from phrases(words)
