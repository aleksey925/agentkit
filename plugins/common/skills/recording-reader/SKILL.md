---
name: recording-reader
description: >-
  Get what people say in a video or audio file: a timestamped transcript with
  the speakers told apart, made locally. For a video it also saves still frames
  of the screen (slides, documents, names) to support the transcript. Use when
  the user gives a recording with speech (a call, meeting, lesson, talk,
  podcast, voice note, narrated screen recording; mp4, mov, mkv, webm, mp3,
  m4a, wav and so on) and wants to know what is in it, or when another skill
  needs a transcript or frames from one. Not a tool for working with video
  itself: for a clip without speech, or a question about motion, animation,
  visual glitches or editing, use ffmpeg directly.
---

# Working with a video or audio file

A recording carries two sources, and they answer different questions:

- **the sound** says what people said, who said it and in what order;
- **the picture** shows what was on screen: slides, documents, code, names. It
  is the only place where text is spelled correctly.

Pull each one out on its own, then read them together. This skill gives the
tools for both and the order to use them in. What to do with the result (notes,
a summary, a word list) is up to the task or the skill that called this one.

## File resolution

`SKILL_DIR` is the absolute path of the folder that contains this SKILL.md.
Every command below goes through `SKILL_DIR/scripts/media.sh`; `--help` on each
command lists all options.

## Setup and the cache

The script needs `bash`, plus `ffmpeg` (built with libwebp), `ffprobe` and `uv`
on `PATH`. A system Python is not needed: `uv` downloads its own. When `mise`
has `ffmpeg` or `uv` installed but the current folder does not enable them, the
script takes them from `mise` itself. The plain `ffprobe` and `ffmpeg` commands
in this file do not: when one fails with `No version is set for shim`, run it
as `mise x ffmpeg -- ffprobe ...`. When `media.sh` stops and points here, ask
the user before installing the missing tool:

| Tool               | macOS                 | Debian, Ubuntu                                     |
| ------------------ | --------------------- | -------------------------------------------------- |
| `ffmpeg` `ffprobe` | `brew install ffmpeg` | `sudo apt install ffmpeg`                          |
| `uv`               | `brew install uv`     | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

Everything else the script builds itself on first use and keeps in one cache
folder:

    $RECORDING_READER_CACHE     default: ~/.cache/agentkit/recording-reader
      venv/                     the speech and speaker models' libraries
      python/                   the interpreter the venv runs on
      models/                   speech models, HF_HOME points here

The cache is shared by every project and every skill that uses this one, so a
model downloads once. `parakeet-ultra` is about 1.2 GB, `large-v3-turbo` about
1.6 GB, `large-v3` about 3 GB, the speaker model about 0.4 GB, `cohere` about
0.9 GB, a `tinyasr` pack about 35 MB. Never delete the cache and never install
these packages anywhere else. On a machine that is rebuilt often, such as a
container, set `RECORDING_READER_CACHE` to a folder that survives the rebuild.

The first `transcribe` builds the venv and downloads the model, which takes a
few minutes. A warning about `HF_TOKEN` during the download is harmless.

## Order of work

1. Run `read` in the background. It makes everything at once, and an hour of a
   call takes about eight minutes:

       "SKILL_DIR/scripts/media.sh" read <file> <out-dir> \
           [--model cohere --language ja]

   | In `<out-dir>`         | What it is                                         |
   | ---------------------- | -------------------------------------------------- |
   | `contact-sheet-N.webp` | the map of the recording, ready first              |
   | `frames/`              | every screen that appeared and stopped moving      |
   | `transcript.txt`       | what was said, with the speakers told apart        |
   | `speakers/`            | up to three frames of each speaker while they talk |

   For a sound file, or a video that is only a cover, it makes the transcript
   alone. With one voice there is no `speakers/`.

2. While it runs, read every contact sheet, then open the key frames they point
   at.
3. Read the transcript end to end, with the frames in mind. Names and terms
   that the speech model garbled are usually readable on a frame.
4. When there are several speakers, put names in place of the numbers, see "Who
   is who".

When nobody talks in the recording, or the question is only about the picture,
skip the speech: run `contact-sheet` and `key-frames` alone.

The sections below describe each part. Run one alone when you need only that,
or to redo it with other options: `transcribe`, `contact-sheet`, `key-frames`,
`frame`.

## transcribe

    "SKILL_DIR/scripts/media.sh" transcribe <file> <out.txt> \
        [--model cohere --language ja] [--start 720 --duration 180]

Writes one line per phrase, `[HH:MM:SS] Speaker 1: text`, and starts a new line
where the voice changes. Times are from the start of the file, also when
`--start` is given. Speakers are numbered in the order they first talk, and a
recording with one voice gets no labels. The voices are told apart by
`nvidia/Nemotron-3-Diarization`, in any language, up to 8 of them.

At the end it prints how long each speaker talked and when their longest lines
were:

    Speaker 2: talks for 00:01:38, longest lines at 00:04:42, 00:04:59, 00:13:19

Pick the model by the language of the speech:

| Speech                                               | Options                                    |
| ---------------------------------------------------- | ------------------------------------------ |
| a European language, or several mixed; when in doubt | none, `parakeet-ultra`                     |
| Arabic, Chinese, Japanese, Korean, Vietnamese        | `--model cohere --language ja`             |
| another language that `parakeet-ultra` does not know | `--model tinyasr --language tr`            |
| a language `tinyasr` lacks                           | `--model large-v3-turbo --language <code>` |

`parakeet-ultra` knows English, Russian, Ukrainian, German, French, Spanish,
Italian, Portuguese, Dutch, Polish, Czech, Slovak, Slovene, Croatian,
Bulgarian, Romanian, Hungarian, Greek, Swedish, Danish, Finnish, Estonian,
Latvian, Lithuanian and Maltese. It finds the language itself and takes no
`--language`. On a whole recording it drops sentences where the language
changes, so the script hears each remark once more on its own and takes the
second try where it is clearly better. Short replies of one to three words can
still be missing. In mixed speech each language comes out mostly in its own
alphabet.

`cohere` (Cohere Transcribe 2 Nano) also knows Greek, English, German, French,
Spanish, Italian, Portuguese, Dutch and Polish, but not Russian. `tinyasr`
knows over 70 languages, among them Turkish, Hebrew, Persian and Hindi. A wrong
code prints the whole list of either.

**Be careful with `cohere` and `tinyasr` in mixed speech.** They take one
language and give no warning about the others. `cohere` writes down everything
it hears as if it were its own language: Russian next to Greek becomes Greek or
Polish sentences that nobody said. `tinyasr` leaves the other language out or
turns it into nonsense; with `--language ru` it writes English terms in
English, but loses whole English sentences. Many recordings are mixed even when
they do not look so: people who speak Russian at work put English terms,
product names and whole phrases into it. So:

- never take them for the main transcript of a work meeting, a call or
  dictation in a language `parakeet-ultra` knows, even if it seems to be one
  language;
- take one as the main model only when `parakeet-ultra` does not know the
  language. Then expect foreign terms and names to be wrong or missing, check
  them against the frames, and say so in the result;
- take `cohere` as the main model for Greek when you are sure that nothing but
  Greek is spoken;
- in all other cases it is only a second transcript to compare with.

`parakeet-ultra` is weak in Greek. For Greek, and for a language lesson or
another mixed recording, make a second transcript of the language that came out
badly, with `cohere` when it knows it: `--model cohere --language el`. Take
from it only the lines where that language is spoken; the first transcript
shows which ones they are.

Without `--language` Whisper guesses the language from the first 30 seconds,
and a silent start gives a wrong guess. When you do not know the language,
first run a minute with speech in it, with
`--model large-v3-turbo --start <s> --duration 60`: it prints
`detected language`.

All audio tracks of a file are mixed together, because some recorders keep the
microphone and the other side of the call apart. When the two channels of a
stereo track carry the same sound, only one is used: call apps shift one of
them, and the sum would blur the speech. When the tracks are translations of
each other, as in a film, cut out one first:
`ffmpeg -i <file> -map 0:a:0 one.wav`.

## Who is who

The model tells voices apart but does not know names. Find them yourself, from
the strongest source to the weakest:

1.  **The picture.** Look at the frames in `speakers/`, or grab one at each of
    the printed moments of a speaker: only one person talks then. In a call,
    most apps mark the tile of the person who is talking. In filmed video, see
    whose lips move and look for a caption or a name badge. Check two or three
    moments, because the mark can lag behind the voice. Two traps in calls: an
    app may not mark the person who made the recording (Teams does not), so
    when one speaker talks and no tile is ever marked, it is most likely them;
    and a name in the corner of a shared screen is the one who shares, not the
    one who talks.
2.  **The words.** This is all there is in an audio file. People introduce
    themselves, a host names the guests, and a person called by name usually
    answers in the next line.
3.  **The role.** When no name comes up, a role seen from the talk ("teacher",
    "client") is still better than a number.

Then replace the labels in the transcript, for example:

    sed -e 's/] Speaker 1:/] Anna:/' -e 's/] Speaker 2:/] Client:/' \
        transcript.txt > named.txt

Keep the number when you are not sure, and say so: a wrong name puts words in
somebody's mouth.

## contact-sheet

    "SKILL_DIR/scripts/media.sh" contact-sheet <video> <out-dir> \
        [--every <seconds>] [--columns 4] [--rows 6]

Takes one frame a minute, or 24 frames in all when the video is shorter than 24
minutes; `--every` sets another step. It starts at half the step and tiles them
into `contact-sheet-N.webp`, left to right and top to bottom. It prints the
time range of each sheet. Text on the tiles is too small to read and that is
fine: a sheet is the map of the recording. It shows where the screen changes,
where a camera fills the screen, and which stretches are worth a closer look.

## key-frames

    "SKILL_DIR/scripts/media.sh" key-frames <video> <out-dir> \
        [--min-change 3] [--width 2000]

Looks at every second of the video and saves the whole frame as `HH-MM-SS.webp`
each time a new screen appears and stops moving. An hour of screen recording
takes about two minutes. There is nothing to set up: parts of the picture that
move all the time, such as cameras or a playing video, are found and left out,
wherever they are and even when the windows move.

- `--min-change` is how much of the screen, in percent, must change to make a
  new frame. Lower it when a whiteboard fills up slowly or the document takes a
  small part of the screen.
- `--width` is the largest width of a saved frame. The default keeps the text
  of a shared window readable.

It also prints the stretches somebody scrolled through without a stop:

    scrolled through without a stop: 00:21:41 - 00:21:49

No frame is saved from them. Movement in one place for more than about 12
seconds counts as a playing video, so a long scroll is not reported, and the
screen right after it can be missed too. Compare the frames with the contact
sheet. When one may hold something you have not seen, grab a moment from it
with `frame`.

This is made for screens. In filmed footage, where the whole picture moves, it
keeps almost nothing: use `contact-sheet` with a small `--every` instead.

Then curate the result: delete near-duplicates and frames with nothing useful,
and rename each keeper so the name says what is on it. The frames show the
whole screen, so before a frame goes into a result that others will see, check
it for windows that do not belong there, and crop those out.

## frame

    "SKILL_DIR/scripts/media.sh" frame <video> <out-dir> 15:50 1:02:10 \
        [--crop 2980:1640:20:440] [--width 2000]

Saves the screen at each of the given times as `HH-MM-SS.webp`. `--crop` is
`width:height:left:top` in pixels of the video, not of a saved frame, which can
be smaller. Do not seek with plain ffmpeg instead: some recorders store a frame
only when the screen changes, and ffmpeg then returns the screen that comes
next.

## Plain ffmpeg for the rest

Put `-ss` before `-i`: ffmpeg then jumps to that point instead of decoding
everything before it, which matters on a file of several gigabytes.

    # a slice, three minutes from 12:00, without re-encoding
    ffmpeg -v error -ss 720 -t 180 -i <file> -c copy slice.mp4 -y

    # the sound only, in the format speech tools expect
    ffmpeg -v error -i <file> -vn -ac 1 -ar 16000 -c:a pcm_s16le audio.wav -y

A slice made with `-c copy` starts at the nearest key frame of the stream, so
it can begin a few seconds early. Drop `-c copy` when the cut must be exact.

## Known traps

1.  **Words of a second language are a guess.** With `parakeet-ultra` they
    mostly come out in their own alphabet, but with spelling mistakes, and a
    short phrase can land in a related language (Ukrainian or Latin letters
    instead of Greek). Slow, unclear speech can even turn into an English
    sentence that nobody said. Do not trust their spelling; check them against
    a frame.
2.  **Whisper loses and invents text.** `large-v3-turbo` skips a few seconds
    where someone reads a fast list, and sometimes repeats one phrase for
    minutes. A forced `--language` the speech is not mostly in makes it
    translate the speech or invent subtitle boilerplate
    (`Υπότιτλοι AUTHORWAVE`). Use Whisper only when the other models do not
    know the language. To check a doubtful stretch, redo only that stretch with
    the full model:
    `--model large-v3 --language <code> --start <s> --duration <s>`.
3.  **Memory.** `parakeet-ultra` peaks at about 5.7 GB, whatever the length.
    `cohere` peaks at about 4.7 GB on 15 minutes, `tinyasr` itself needs about
    0.5 GB. The speaker model runs with every model and takes 1.6 GB on 17
    minutes and 4.8 GB on an hour and a half, so split a recording of several
    hours with `--start` and `--duration`. The numbers start anew in each part.
    `large-v3-turbo` peaks at about 2.8 GB on an hour of speech. `large-v3`
    peaks at about 5.6 GB and gets killed on anything longer than a few minutes
    on an 8 GB machine, which is why the step above cuts a stretch first.
4.  **Speaker labels are a good guess.** In three test meetings of four people
    1 to 6 words in a hundred got the wrong speaker. The mistakes sit where
    people interrupt each other, on short replies such as "yes", and between
    two similar voices, which can even merge into one speaker. Before you write
    down who promised or decided something, check that the lines around it make
    sense with that speaker. With more than 8 people some share a number.
5.  **Key frames miss small changes.** A whiteboard where a few words are added
    at a time may stay under the limit. When a contact sheet shows a screen you
    have no key frame for, lower `--min-change` or grab that moment with
    `frame`.
6.  **A screen recording catches everything on the screen.** Mail, chats,
    terminals and other windows show up whenever the recorder ran during a
    break. Spot them on the contact sheets, skip those frames, and never copy
    their content into the result.

## Changing this skill

Before you try a new speech model or change how speech is recognized, read
`references/decisions.md`: what was tried, the numbers and the refusals. It is
not needed for reading a recording.
