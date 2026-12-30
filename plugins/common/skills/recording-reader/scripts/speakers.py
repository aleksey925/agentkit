"""Who said which word: joins recognized words with the turns of each voice."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby

# the recognizer stretches the last word of a phrase over the pause after it,
# where the next person may already be talking
WORD_CORE = 0.3
SWITCH_INSIDE_PHRASE = 0.5
SWITCH_BETWEEN_PHRASES = 0.2
MOMENTS = 3


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Turn:
    start: float
    end: float
    voice: int


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    speaker: int
    text: str


@dataclass(frozen=True)
class Speaker:
    number: int
    seconds: float
    moments: list[float]


def silent_shares(words: list[Word], turns: list[Turn], voices: list[int]) -> list[dict[int, float]]:
    """For every word, the share of its beginning during which each voice was not heard."""
    by_second: dict[int, list[Turn]] = {}
    for turn in turns:
        for second in range(int(turn.start), int(turn.end) + 1):
            by_second.setdefault(second, []).append(turn)

    result: list[dict[int, float]] = []
    for word in words:
        end = max(min(word.end, word.start + WORD_CORE), word.start + 0.01)
        nearby = {turn for second in range(int(word.start), int(end) + 1) for turn in by_second.get(second, [])}
        heard = dict.fromkeys(voices, 0.0)
        for turn in nearby:
            heard[turn.voice] += max(0.0, min(end, turn.end) - max(word.start, turn.start))
        result.append({voice: 1 - min(1.0, heard[voice] / (end - word.start)) for voice in voices})
    return result


def label_words(phrases: list[list[Word]], turns: list[Turn]) -> list[int]:
    """The voice of every word.

    Picks the cheapest path over the whole recording: a word costs the share
    of it where its voice is silent, and a change of voice costs extra, less
    so between phrases. Word by word choices would cut lines on every overlap.
    """
    voices = sorted({turn.voice for turn in turns}) or [0]
    words = [word for phrase in phrases for word in phrase]
    opens_phrase = [index == 0 for phrase in phrases for index in range(len(phrase))]

    totals = dict.fromkeys(voices, 0.0)
    came_from: list[dict[int, int]] = []
    for silent, opens in zip(silent_shares(words, turns, voices), opens_phrase, strict=True):
        cheapest = min(totals, key=totals.__getitem__)
        switched = totals[cheapest] + (SWITCH_BETWEEN_PHRASES if opens else SWITCH_INSIDE_PHRASE)
        came_from.append({voice: voice if totals[voice] <= switched else cheapest for voice in voices})
        totals = {voice: silent[voice] + min(totals[voice], switched) for voice in voices}

    voice = min(totals, key=totals.__getitem__)
    labels: list[int] = []
    for origin in reversed(came_from):
        labels.append(voice)
        voice = origin[voice]
    return labels[::-1]


def split_by_speaker(phrases: list[list[Word]], turns: list[Turn]) -> list[Line]:
    """One line per phrase, cut where the voice changes. Speakers are numbered from 1 as they appear."""
    labels = iter(label_words(phrases, turns))
    numbers: dict[int, int] = {}
    lines: list[Line] = []
    for phrase in phrases:
        # labels go second: zip would take one too many from them at the end of a phrase
        for voice, group in groupby(zip(phrase, labels, strict=False), key=lambda pair: pair[1]):
            words = [word for word, _ in group]
            number = numbers.setdefault(voice, len(numbers) + 1)
            lines.append(Line(words[0].start, words[-1].end, number, "".join(word.text for word in words).strip()))
    return lines


def summarize(lines: list[Line], offset: float = 0.0) -> list[Speaker]:
    """How long each speaker talked, and the middles of their longest lines."""
    result: list[Speaker] = []
    for number in sorted({line.speaker for line in lines}):
        own = sorted((line for line in lines if line.speaker == number), key=lambda line: line.start - line.end)
        moments = sorted(offset + (line.start + line.end) / 2 for line in own[:MOMENTS])
        result.append(Speaker(number, sum(line.end - line.start for line in own), moments))
    return result
