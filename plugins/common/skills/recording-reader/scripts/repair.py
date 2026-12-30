"""Bring back speech that Parakeet lost where the language changes.

On a whole recording the model skips or misspells the remarks that change the
language, but on a remark alone it hears them. It is weaker on short remarks
without context, so the second try wins only where the difference is large.
"""

import unicodedata
from collections import Counter

from speakers import Turn, Word

REMARK_PAUSE = 0.8
REMARK_SECONDS = 25.0
SHORTEST_REMARK = 1.0
MARGIN = 0.2
LONGEST_WORD_START = 0.3
RICHER_WORDS = 4
RICHER_SHARE = 1.3
OTHER_ALPHABET_WORDS = 6
OTHER_ALPHABET_SHARE = 0.7


def remarks(turns: list[Turn]) -> list[Turn]:
    """Stretches of one voice with only short pauses, in order and without overlaps."""
    result: list[Turn] = []
    for turn in sorted(turns, key=lambda turn: turn.start):
        last = result[-1] if result else None
        if last and turn.end <= last.end:
            continue
        if (
            last
            and turn.voice == last.voice
            and turn.start - last.end <= REMARK_PAUSE
            and turn.end - last.start <= REMARK_SECONDS
        ):
            result[-1] = Turn(last.start, turn.end, last.voice)
        else:
            result.append(Turn(max(turn.start, last.end) if last else turn.start, turn.end, turn.voice))
    return result


def windows(turns: list[Turn], seconds: float) -> list[tuple[float, float]]:
    """The remarks worth a second try, with a margin that never reaches into the next remark."""
    found = remarks(turns)
    ends = [0.0, *(remark.end for remark in found)]
    starts = [*(remark.start for remark in found), seconds]
    margins = [min(MARGIN, max(start - end, 0) / 2) for end, start in zip(ends, starts, strict=True)]
    return [
        (remark.start - before, min(remark.end + after, seconds))
        for remark, before, after in zip(found, margins, margins[1:], strict=False)
        if remark.end - remark.start >= SHORTEST_REMARK
    ]


def alphabet(words: list[Word]) -> str | None:
    seen = Counter(
        unicodedata.name(letters[0], "").split(" ")[0]
        for word in words
        if (letters := [char for char in word.text if char.isalpha()])
    )
    return seen.most_common(1)[0][0] if seen else None


def is_better(again: list[Word], first: list[Word]) -> bool:
    richer = len(again) >= max(RICHER_WORDS, len(first) * RICHER_SHARE + 2)
    long_enough = len(again) >= max(OTHER_ALPHABET_WORDS, len(first) * OTHER_ALPHABET_SHARE)
    return richer or (long_enough and alphabet(again) != alphabet(first))


def place(word: Word) -> float:
    return (word.start + min(word.end, word.start + LONGEST_WORD_START)) / 2


def repair(phrases: list[list[Word]], window: tuple[float, float], again: list[Word]) -> list[list[Word]]:
    """Put the second try in place of the words said in the window, if it is better."""
    start, end = window
    first = [word for phrase in phrases for word in phrase if start <= place(word) < end]
    again = [word for word in again if start <= place(word) < end]
    if not is_better(again, first):
        return phrases
    result = [again]
    for phrase in phrases:
        result.append([word for word in phrase if place(word) < start])
        result.append([word for word in phrase if place(word) >= end])
    return sorted((phrase for phrase in result if phrase), key=lambda phrase: phrase[0].start)
