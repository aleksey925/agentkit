"""TinyASR: small models for over 70 languages, one language per run. https://github.com/dkaraush/tinyasr

Runs the project's own WebAssembly build, so nothing has to be compiled for the machine.
"""

from __future__ import annotations

import gzip
import json
import shutil
import sys
import time
import urllib.request
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any

from speakers import Word

if TYPE_CHECKING:
    import numpy as np

SOURCE = "https://raw.githubusercontent.com/dkaraush/tinyasr/c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
# a language is taken from the first pack that has it
PACKS = [
    "en-ru-uk",
    "en-es-it-pt",
    "fr-de",
    "el",
    "tr-az",
    "ar",
    "he",
    "fa",
    "hi-mr-ur",
    "ja",
    "zh",
    "yue",
    "ko",
    "vi",
    "id-ms",
    "th-lo",
    "pl-cs-sk",
    "nl-sv-no-da-is-af",
    "hu-fi-et",
    "bg-sr-hr-bs-sl-mk",
    "ro-sq",
    "lt-lv",
    "be",
    "ka-hy",
    "kk-ky",
    "uz",
    "tg",
    "tk",
    "tt-ba",
    "mn",
    "ku",
    "bn",
    "gu-bn-pa-si-or-as",
    "ta-te-kn-ml",
    "am",
    "my",
    "en-km",
]
PHRASE_PAUSE = 1.0
SENTENCE_ENDS = tuple(".?!;…。？！؟।")
PUSH_SAMPLES = 160_000
ERROR_BYTES = 512


def pack_of(language: str) -> str | None:
    return next((pack for pack in PACKS if language.lower() in pack.split("-")), None)


def languages() -> list[str]:
    return sorted({language for pack in PACKS for language in pack.split("-")})


def phrases(words: list[dict[str, Any]]) -> list[list[Word]]:
    """TinyASR gives a flat list of words: cut it after a sentence or a pause."""
    result: list[list[Word]] = []
    for before, word in pairwise([None, *words]):
        if before is None or before["text"].endswith(SENTENCE_ENDS) or word["start"] - before["end"] > PHRASE_PAUSE:
            result.append([])
        space = "" if word.get("join") else " "
        result[-1].append(Word(word["start"], word["end"], space + word["text"]))
    return result


def fetch(name: str, cache: Path) -> bytes:
    path = cache / "tinyasr" / SOURCE.rsplit("/", 1)[-1] / Path(name).name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".partial")
        with urllib.request.urlopen(f"{SOURCE}/{name}", timeout=60) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out)
        # urllib takes a dropped connection for the end of the file
        if partial.stat().st_size != int(response.headers["Content-Length"]):
            sys.exit(f"the download of {name} broke off, run the command again")
        partial.rename(path)
    data = path.read_bytes()
    return gzip.decompress(data) if name.endswith(".gz") else data


class Engine:
    def __init__(self, wasm: bytes) -> None:
        import wasmtime

        engine = wasmtime.Engine()
        self.store = wasmtime.Store(engine)
        clock = wasmtime.Func(self.store, wasmtime.FuncType([], [wasmtime.ValType.f64()]), time.monotonic)
        self.exports = wasmtime.Instance(self.store, wasmtime.Module(engine, wasm), [clock]).exports(self.store)
        self.memory = self.exports["memory"]

    def call(self, name: str, *args: int) -> int:
        return self.exports[f"tinyasr_{name}"](self.store, *args)

    def put(self, data: bytes) -> int:
        address = self.call("alloc", len(data))
        self.memory.write(self.store, data, address)
        return address

    def text(self, address: int) -> str:
        found = b""
        while b"\0" not in found:
            end = min(address + 65536, self.memory.data_len(self.store))
            found += bytes(self.memory.read(self.store, address, end))
            address = end
        return found.split(b"\0", 1)[0].decode()


def recognize(samples: np.ndarray, language: str, cache: Path) -> Iterator[list[Word]]:
    pack = pack_of(language)
    engine = Engine(fetch("web/tinyasr-relaxed.wasm", cache))
    error = engine.put(bytes(ERROR_BYTES))
    recognizer, vad = fetch(f"models/{pack}.tzf.gz", cache), fetch("models/silero_vad.onnx.gz", cache)
    model = engine.call("load", engine.put(recognizer), len(recognizer), engine.put(vad), len(vad), error, ERROR_BYTES)
    file = model and engine.call("file_new", model, engine.put(f"{language}\0".encode()), 0, error, ERROR_BYTES)
    if not file:
        sys.exit(f"tinyasr: {engine.text(error)}")

    words: list[dict[str, Any]] = []

    def drain() -> None:
        while ready := engine.call("file_next", file):
            words.extend(json.loads(engine.text(ready)))

    for first in range(0, len(samples), PUSH_SAMPLES):
        chunk = samples[first : first + PUSH_SAMPLES]
        address = engine.put(chunk.tobytes())
        engine.call("file_push", file, address, len(chunk))
        engine.call("dealloc", address, chunk.nbytes)
        drain()
    engine.call("file_finish", file)
    drain()
    yield from phrases(words)
