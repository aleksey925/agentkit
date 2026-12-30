import importlib.util
import subprocess
import sys
import wave
from array import array
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from repo_paths import REPO_ROOT

SCRIPTS = REPO_ROOT / "plugins/common/skills/recording-reader/scripts"
SCRIPT = SCRIPTS / "media.py"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


media = load("media")
speakers = load("speakers")
repair = load("repair")
greek = load("greek")
tinyasr = load("tinyasr")
cohere = load("cohere")

COLORS = ("red", "blue", "green")
SCENE_SECONDS = 20


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "00:00:00"), (75.9, "00:01:15"), (3725, "01:02:05")],
    ids=["zero", "drops-fraction", "over-an-hour"],
)
def test_stamp(seconds: float, expected: str) -> None:
    # act
    result = media.stamp(seconds)

    # assert
    assert result == expected


def test_pick_screens__new_screen__keeps_it_once_settled() -> None:
    # arrange
    grids = [grid(0)] * 30 + [grid(100)] + [grid(50)] * 30

    # act
    result = media.pick_screens(grids, 3.0)

    # assert
    assert result == ([0, 31], [])


def test_pick_screens__camera_in_a_corner__ignores_it() -> None:
    # arrange
    camera = media.CELLS // 5
    grids = [grid(0, camera, second % 2 * 100) for second in range(60)]

    # act
    result = media.pick_screens(grids, 3.0)

    # assert
    assert result == ([0], [])


def test_pick_screens__change_below_the_limit__skips_it() -> None:
    # arrange
    grids = [grid(0)] * 30 + [grid(0, media.CELLS // 50, 100)] * 30

    # act
    result = (media.pick_screens(grids, 3.0), media.pick_screens(grids, 1.0))

    # assert
    assert result == (([0], []), ([0, 30], []))


def test_pick_screens__long_scroll__reports_the_stretch() -> None:
    # arrange
    grids = [grid(0)] * 30 + [grid(40), grid(80), grid(120)] + [grid(160)] * 30

    # act
    result = media.pick_screens(grids, 3.0)

    # assert
    assert result == ([0, 33], [(29, 32)])


def test_key_frames__scene_changes__keeps_one_frame_per_scene(clip: Path, tmp_path: Path) -> None:
    # arrange
    out = tmp_path / "frames"

    # act
    run_media("key-frames", str(clip), str(out))

    # assert
    assert sorted(path.name for path in out.iterdir()) == [
        f"{media.stamp(index * SCENE_SECONDS).replace(':', '-')}.webp" for index in range(len(COLORS))
    ]


@pytest.mark.parametrize(("interval", "expected"), [(5, True), (100, False)], ids=["every-second", "sparse"])
@pytest.mark.usefixtures("ffmpeg_ready")
def test_key_packets_every_second(tmp_path: Path, interval: int, expected: bool) -> None:
    # arrange
    video = tmp_path / "video.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=red:s=320x180:d=20:r=5", "-c:v", "libx264", "-g", str(interval), str(video))

    # act
    result = media.key_packets_every_second(video)

    # assert
    assert result is expected


def test_contact_sheet__more_tiles_than_a_sheet__splits_into_sheets(clip: Path, tmp_path: Path) -> None:
    # act
    result = run_media("contact-sheet", str(clip), str(tmp_path), "--every", "10", "--columns", "4", "--rows", "1")

    # assert
    assert (sorted(path.name for path in tmp_path.iterdir()), result.stdout.splitlines()) == (
        ["contact-sheet-1.webp", "contact-sheet-2.webp"],
        [
            f"{tmp_path / 'contact-sheet-1.webp'}: 00:00:05 - 00:00:35",
            f"{tmp_path / 'contact-sheet-2.webp'}: 00:00:45 - 00:00:55",
        ],
    )


@pytest.mark.usefixtures("ffmpeg_ready")
def test_key_frames__audio_only__exits_with_error(tmp_path: Path) -> None:
    # arrange
    audio = tmp_path / "tone.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=440:d=2", str(audio))

    # act
    result = run_media("key-frames", str(audio), str(tmp_path / "frames"), check=False)

    # assert
    assert (result.returncode, result.stderr) == (1, f"{audio} has no video stream\n")


def test_key_frames__frames_stored_only_on_change__times_are_right(clip: Path, tmp_path: Path) -> None:
    # arrange
    sparse = tmp_path / "sparse.mp4"
    ffmpeg("-i", str(clip), "-vf", "mpdecimate=max=0", "-fps_mode", "vfr", "-c:v", "libx264", str(sparse))
    out = tmp_path / "frames"

    # act
    run_media("key-frames", str(sparse), str(out))

    # assert
    assert sorted(path.name for path in out.iterdir()) == ["00-00-00.webp", "00-00-20.webp", "00-00-40.webp"]


def test_contact_sheet__one_picture_with_long_sound__makes_a_sheet(ffmpeg_ready: None, tmp_path: Path) -> None:
    # arrange
    video = tmp_path / "still.mp4"
    picture = ("-f", "lavfi", "-i", "color=red:s=320x180:d=1:r=1")
    ffmpeg(*picture, "-f", "lavfi", "-i", "sine=440:d=24", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video))

    # act
    result = run_media("contact-sheet", str(video), str(tmp_path))

    # assert
    assert result.stdout == f"{tmp_path / 'contact-sheet-1.webp'}: 00:00:00 - 00:00:23\n"


def test_probe__cover_picture__is_not_a_video(ffmpeg_ready: None, tmp_path: Path) -> None:
    # arrange
    audio = tmp_path / "cover.mp3"
    sources = ("-f", "lavfi", "-i", "sine=440:d=2", "-f", "lavfi", "-i", "color=red:s=64x64:d=1:r=1")
    ffmpeg(*sources, "-map", "0", "-map", "1", "-frames:v", "1", "-c:v", "png", str(audio))

    # act
    result = media.probe(audio)

    # assert
    assert (result.has_video, result.audio_channels) == (False, [1])


def test_extract_audio__sounds_on_two_tracks_with_a_late_start__keeps_both_in_place(
    ffmpeg_ready: None, tmp_path: Path
) -> None:
    # arrange
    source = tmp_path / "tracks.mkv"
    early = ("-f", "lavfi", "-i", "sine=440:d=1")
    late = ("-itsoffset", "5", "-f", "lavfi", "-i", "sine=880:d=1")
    ffmpeg(*early, *late, "-map", "0", "-map", "1", str(source))
    whole, part = tmp_path / "whole.wav", tmp_path / "part.wav"

    # act
    media.extract_audio(source, whole, 0, None)
    media.extract_audio(source, part, 3, 2.5)

    # assert
    assert (loud_seconds(whole), loud_seconds(part)) == ([0, 5], [2])


def test_extract_audio__stereo_track__keeps_both_channels(ffmpeg_ready: None, tmp_path: Path) -> None:
    # arrange
    source = tmp_path / "stereo.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=duration=1", "-ac", "2", str(source))

    # act
    media.extract_audio(source, tmp_path / "audio.wav", 0, None)

    # assert
    with wave.open(str(tmp_path / "audio.wav")) as result:
        assert (result.getnchannels(), result.getframerate()) == (2, media.SAMPLE_RATE)


@pytest.mark.parametrize(
    ("right", "expected"),
    [([0.2, 0.0, 0.41, 0.1], True), ([0.0, 0.4, 0.1, 0.3], False), ([0.0, 0.0, 0.0, 0.0], False)],
    ids=["copy", "another-person", "silent"],
)
def test_same_sound(right: list[float], expected: bool) -> None:
    # act
    result = media.same_sound([0.2, 0.0, 0.4, 0.1], right)

    # assert
    assert result == expected


@pytest.mark.parametrize(("value", "expected"), [("950", 950), ("15:50", 950), ("01:00:02.5", 3602.5)])
def test_seconds_of(value: str, expected: float) -> None:
    # act
    result = media.seconds_of(value)

    # assert
    assert result == expected


def test_frame__several_times_and_a_crop__saves_each(clip: Path, tmp_path: Path) -> None:
    # act
    media.main(["frame", str(clip), str(tmp_path), "10", "0:30", "--crop", "100:60:10:10"])

    # assert
    found = {path.name: color_of(path) for path in sorted(tmp_path.iterdir())}
    assert found == {"00-00-10.webp": "red", "00-00-30.webp": "blue"}


def test_extract_audio__no_sound__exits_with_error(clip: Path, tmp_path: Path) -> None:
    # act & assert
    with pytest.raises(SystemExit, match="has no audio stream"):
        media.extract_audio(clip, tmp_path / "audio.wav", 0, None)


def loud_seconds(audio: Path) -> list[int]:
    with wave.open(str(audio)) as handle:
        rate = handle.getframerate()
        samples = array("h", handle.readframes(handle.getnframes()))
    return [first // rate for first in range(0, len(samples), rate) if max(samples[first : first + rate // 4]) > 500]


def test_split_by_speaker__voice_changes_inside_a_phrase__cuts_the_line() -> None:
    # arrange
    phrases = [spoken(0, "are you ready yes I am"), spoken(6, "good")]
    turns = [speakers.Turn(0, 3, 5), speakers.Turn(3, 6, 2), speakers.Turn(6, 7, 5)]

    # act
    result = speakers.split_by_speaker(phrases, turns)

    # assert
    assert result == [
        speakers.Line(0, 3, 1, "are you ready"),
        speakers.Line(3, 6, 2, "yes I am"),
        speakers.Line(6, 7, 1, "good"),
    ]


def test_split_by_speaker__short_overlap__keeps_the_line_whole() -> None:
    # arrange
    phrases = [spoken(0, "one two three four")]
    turns = [speakers.Turn(0, 2.2, 0), speakers.Turn(2.2, 2.3, 1), speakers.Turn(2.3, 4, 0)]

    # act
    result = speakers.split_by_speaker(phrases, turns)

    # assert
    assert result == [speakers.Line(0, 4, 1, "one two three four")]


def test_split_by_speaker__last_word_stretched_over_a_reply__stays_with_its_voice() -> None:
    # arrange
    phrases = [[speakers.Word(0, 1, " an"), speakers.Word(1, 4, " eagle")], spoken(4, "right")]
    turns = [speakers.Turn(0, 1.5, 0), speakers.Turn(1.8, 5, 1)]

    # act
    result = speakers.split_by_speaker(phrases, turns)

    # assert
    assert result == [speakers.Line(0, 4, 1, "an eagle"), speakers.Line(4, 5, 2, "right")]


def test_split_by_speaker__no_voices_found__uses_one_speaker() -> None:
    # act
    result = speakers.split_by_speaker([spoken(0, "hello there")], [])

    # assert
    assert result == [speakers.Line(0, 2, 1, "hello there")]


def test_split_by_speaker__no_words__returns_nothing() -> None:
    # act
    result = speakers.split_by_speaker([], [speakers.Turn(0, 1, 0)])

    # assert
    assert result == []


def test_remarks__pauses_and_overlaps__joins_and_trims() -> None:
    # arrange
    turns = [
        speakers.Turn(0, 2, 0),
        speakers.Turn(2.5, 4, 0),
        speakers.Turn(3, 3.5, 1),
        speakers.Turn(3.8, 6, 1),
        speakers.Turn(8, 9, 1),
        speakers.Turn(9.5, 34, 1),
    ]

    # act
    result = repair.remarks(turns)

    # assert
    assert result == [
        speakers.Turn(0, 4, 0),
        speakers.Turn(4, 6, 1),
        speakers.Turn(8, 9, 1),
        speakers.Turn(9.5, 34, 1),
    ]


def test_windows__neighbours_and_short_remarks__share_pauses_and_skip() -> None:
    # arrange
    turns = [speakers.Turn(3, 5, 0), speakers.Turn(5.25, 7, 1), speakers.Turn(10, 10.5, 0), speakers.Turn(11, 20, 1)]

    # act
    result = repair.windows(turns, 20)

    # assert
    assert result == [
        (pytest.approx(2.8), pytest.approx(5.125)),
        (pytest.approx(5.125), pytest.approx(7.2)),
        (pytest.approx(10.8), 20),
    ]


@pytest.mark.parametrize(
    ("first", "again", "expected"),
    [
        ("", "she did not call me back", "да she did not call me back так"),
        ("му фенете то фито пано", "μου φαίνεται το φυτό πάνω από", "да μου φαίνεται το φυτό πάνω από так"),
        ("ага", "yeah", "да ага так"),
        ("мы говорим про день", "мы говорим про лень", "да мы говорим про день так"),
    ],
    ids=["lost_sentence", "wrong_alphabet", "short_reply", "no_gain"],
)
def test_repair(first: str, again: str, expected: str) -> None:
    # arrange
    phrases = [[*words_at(0, "да"), *words_at(10, first), *words_at(20, "так")]]

    # act
    result = repair.repair(phrases, (9, 19), words_at(10, again))

    # assert
    assert "".join(word.text for phrase in result for word in phrase).strip() == expected


def test_summarize__many_lines__points_at_the_longest() -> None:
    # arrange
    lines = [
        speakers.Line(0, 10, 1, "a"),
        speakers.Line(10, 12, 2, "b"),
        speakers.Line(12, 13, 1, "c"),
        speakers.Line(20, 24, 1, "d"),
        speakers.Line(30, 36, 1, "e"),
    ]

    # act
    result = speakers.summarize(lines, 100)

    # assert
    assert result == [speakers.Speaker(1, 21, [105, 122, 133]), speakers.Speaker(2, 2, [111])]


@pytest.mark.parametrize(
    ("word", "expected"),
    [("της", "της"), ("σας?", "σας?"), ("προςσταμαι", "προσταμαι"), ("ещς", "ещ"), ("ς", "")],
    ids=["ends-a-word", "before-punctuation", "inside-a-word", "not-greek", "alone"],
)
def test_keep_final_sigma(word: str, expected: str) -> None:
    # act
    result = greek.keep_final_sigma(word)

    # assert
    assert result == expected


@pytest.mark.parametrize(
    ("language", "expected"),
    [("ru", "en-ru-uk"), ("en", "en-ru-uk"), ("fa", "fa"), ("EL", "el"), ("el-GR", None), ("xx", None)],
)
def test_pack_of(language: str, expected: str | None) -> None:
    # act
    result = tinyasr.pack_of(language)

    # assert
    assert result == expected


@pytest.mark.parametrize("sent", [b"whole file", b"whole"], ids=["whole", "broken-off"])
def test_fetch__keeps_only_whole_files(sent: bytes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # arrange
    response = BytesIO(sent)
    response.headers = {"Content-Length": str(len(b"whole file"))}
    monkeypatch.setattr(tinyasr.urllib.request, "urlopen", lambda url, timeout: response)
    whole = sent == b"whole file"

    # act
    with nullcontext() if whole else pytest.raises(SystemExit):
        tinyasr.fetch("web/model.wasm", tmp_path)

    # assert
    assert [path.read_bytes() for path in tmp_path.rglob("model.wasm")] == ([sent] if whole else [])


def test_phrases__sentence_end_and_pause__cut_the_words() -> None:
    # arrange
    words = [
        {"text": "Ναι.", "start": 0, "end": 1},
        {"text": "Από", "start": 1, "end": 2},
        {"text": "πού", "start": 2.5, "end": 3},
        {"text": "日", "start": 5, "end": 6},
        {"text": "本", "start": 6, "end": 7, "join": True},
    ]

    # act
    result = tinyasr.phrases(words)

    # assert
    assert result == [
        [speakers.Word(0, 1, " Ναι.")],
        [speakers.Word(1, 2, " Από"), speakers.Word(2.5, 3, " πού")],
        [speakers.Word(5, 6, " 日"), speakers.Word(6, 7, "本")],
    ]


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        ([(0, 18), (20, 28), (29, 50)], [(0, 28.5), (28.5, 50)]),
        ([(0, 50)], [(0, 30), (30, 50)]),
        ([(0, 40), (10, 12), (42, 50)], [(0, 30), (30, 50)]),
        ([], [(0, 30), (30, 50)]),
    ],
    ids=["last-pause-that-fits", "no-pause", "pause-under-another-voice", "no-voices"],
)
def test_cut_at_pauses(turns: list[tuple[float, float]], expected: list[tuple[float, float]]) -> None:
    # act
    result = cohere.cut_at_pauses([speakers.Turn(start, end, 0) for start, end in turns], 50)

    # assert
    assert result == expected


@pytest.mark.parametrize(
    ("text", "timed", "expected"),
    [
        ("一个篇章的结束。", ["一个", "的", "结", "束"], ["一个篇章", "的", "结", "束。"]),
        ("- Ναι - όχι, ποιο;", ["Ναι", "όχι,", "ποιο;"], ["- Ναι -", "όχι,", "ποιο;"]),
        ("...", [], []),
    ],
    ids=["rare-characters", "lone-punctuation", "nothing-timed"],
)
def test_timed_words(text: str, timed: list[str], expected: list[str]) -> None:
    # arrange
    chunks = [{"text": word, "timestamp": (second, second + 1)} for second, word in enumerate(timed)]

    # act
    result = cohere.timed_words(text, chunks)

    # assert
    assert result == [(word, (second, second + 1)) for second, word in enumerate(expected)]


def spoken(start: int, text: str) -> list[Any]:
    return [speakers.Word(second, second + 1, f" {word}") for second, word in enumerate(text.split(), start)]


def grid(level: int, patch: int = 0, patch_level: int = 0) -> bytes:
    return bytes([patch_level] * patch + [level] * (media.CELLS - patch))


def color_of(picture: Path) -> str:
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(picture),
        "-vf",
        "scale=1:1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    pixel = subprocess.run(command, check=True, capture_output=True).stdout
    return ("red", "green", "blue")[pixel.index(max(pixel))]


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", *args, "-y"], check=True)


def run_media(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=check)


@pytest.fixture(name="ffmpeg_ready", scope="module")
def ffmpeg_ready_fixture() -> None:
    try:
        runnable = subprocess.run(["ffmpeg", "-version"], check=False, capture_output=True).returncode == 0
    except FileNotFoundError:
        runnable = False
    if not runnable:
        pytest.skip("ffmpeg is not runnable")


@pytest.fixture(name="clip", scope="module")
def clip_fixture(ffmpeg_ready: None, tmp_path_factory: pytest.TempPathFactory) -> Path:
    clip = tmp_path_factory.mktemp("media") / "clip.mp4"
    sources = [
        arg for color in COLORS for arg in ("-f", "lavfi", "-i", f"color={color}:s=320x180:d={SCENE_SECONDS}:r=5")
    ]
    inputs = "".join(f"[{index}]" for index in range(len(COLORS)))
    ffmpeg(
        *sources,
        "-filter_complex",
        f"{inputs}concat=n={len(COLORS)}:v=1:a=0",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(clip),
    )
    return clip


def words_at(start: float, text: str) -> list[speakers.Word]:
    return [speakers.Word(start + i, start + i + 0.5, f" {word}") for i, word in enumerate(text.split())]
