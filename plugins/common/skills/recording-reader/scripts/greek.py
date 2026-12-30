"""Gives Parakeet the Greek final sigma, a letter its alphabet does not have."""

from __future__ import annotations

import json
import re

STRAY_SIGMA = re.compile(r"(?<![\u0370-\u03ff\u1f00-\u1fff])ς|ς(?=\w)")


def keep_final_sigma(word: str) -> str:
    """Drop every sigma that does not end a Greek word: there it stood for some other missing letter."""
    return STRAY_SIGMA.sub("", word)


def show_unknown_as_sigma() -> None:
    """Parakeet hears a final sigma as its unknown token, which the runtime silently drops. Spell it out instead."""
    from kestrel.models.parakeet_tdt.tokenizer import ParakeetTokenizer
    from tokenizers import Tokenizer

    load = ParakeetTokenizer.__init__

    def load_with_sigma(self: ParakeetTokenizer, path: str) -> None:
        load(self, path)
        data = json.loads(self.backend.to_str())
        unknown = self.backend.token_to_id("<unk>")
        for token in data["added_tokens"]:
            if token["id"] == unknown:
                token.update(content="ς", special=False)
        model = data["model"]
        model["vocab"] = {"ς" if token == "<unk>" else token: number for token, number in model["vocab"].items()}
        model["unk_token"] = "ς"
        self.backend = Tokenizer.from_str(json.dumps(data))

    ParakeetTokenizer.__init__ = load_with_sigma
