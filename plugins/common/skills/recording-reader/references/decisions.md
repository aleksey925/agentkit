# What was tried and what came out of it

Read this before you try a new speech model or change how speech is recognized.
It keeps the numbers and the refusals, so nobody walks the same circle again.
Add an entry after each such try, also when the answer is no. Newest first.

The number is the share of wrong, lost and invented words, lower is better. For
Japanese and Chinese it counts characters. The sets are short, 2 to 17 minutes:
a difference of up to 3 points between two runs says nothing on its own.

## 2026-12-30: Cohere Transcribe 2 Nano (taken as a second model)

`CohereLabs/cohere-transcribe-2.0-nano`, Apache-2.0, 0.9 GB. The same sets for
all models, from `benchmarks/recording-reader` in the repository:

| Set                       | parakeet-ultra | cohere | tinyasr | large-v3-turbo |
| ------------------------- | -------------- | ------ | ------- | -------------- |
| Greek, read               | 23.0           | 8.0    | 9.5     | 17.7           |
| Greek, dialogue in a call | 6.8            | 3.1    | 13.0    | 16.7           |
| Russian, read             | 5.0            | -      | 7.3     |                |
| Russian, dictation        | 5.2            | -      | 8.5     | 7.0            |
| Russian, podcast          | 8.3            | -      |         |                |
| Ukrainian, read           | 6.0            | -      | 6.3     |                |
| Russian+English           | 7.1            | -      | -       |                |
| Russian+Greek             | 21.0           | -      | -       |                |
| English, read             | 8.4            | 5.7    |         |                |
| English, wide stereo      | 5.7            | 7.4    |         |                |
| English, meeting          | 16.0           | 16.2   |         |                |
| German, read              | 4.1            | 3.3    | 5.3     |                |
| Japanese, read            | -              | 5.0    | 9.7     | 9.2            |
| Chinese, read             | -              | 7.7    | 9.1     | 8.7            |
| Korean, read              | -              | 11.8   | 12.3    | 16.0           |
| Arabic, read              | -              | 13.0   | 15.4    | 16.1           |
| Turkish, read             | -              | -      | 7.7     | 16.7           |
| Hebrew, read              | -              | -      | 25.6    | 55.2           |
| Hindi, read               | -              | -      | 14.2    | 58.6           |

English in wide stereo is made from the same clips as English read, so the gap
between the two rows shows how much a small change in the sound moves a result.
A dash: the model does not know the language. Empty: not measured.

- Not the main model: it has no Russian (100% wrong) and fails on mixed speech
  (Russian+English 60, Russian+Greek 49). These three come from a direct try of
  the model; the skill and the benchmark refuse such runs.
- Taken for the second transcript of Greek. On 15 minutes of a real Greek
  lesson it caught most of the student's Greek, TinyASR skipped more than half.
  This was judged by reading, there is no reference text.
- Taken for Arabic, Chinese, Japanese, Korean and Vietnamese. The lead over
  TinyASR is clear only in Japanese, small in the others, and Vietnamese was
  not measured. It is heavier: 4.7 GB of memory on 15 minutes with the speaker
  model counted, TinyASR alone takes 0.5.
- Its word aligner drops rare Chinese characters and punctuation. `timed_words`
  puts them back; without it Chinese had 19.6 and Japanese 7.6.
- It needs `dtype=torch.float32`: the weights are stored as bfloat16, the sound
  comes as float32, and the mix stops with an error on a CPU.
- The bigger `cohere-transcribe-2.0` (4.3 GB) was not tried.

The entries below were measured before this benchmark was put together, on
other clips of the same kinds. Compare numbers only inside one entry.

## 2026-12-30: ideas from macparakeet

A Mac app around the same Parakeet model,
https://github.com/moona3k/macparakeet. It is GPL-3.0, so only ideas can be
taken, not code.

Taken: one command that does all the steps (`read`) and frames of each speaker
while they talk.

Not taken:

- a list of known names and terms that the model is pushed towards: needs one
  more model, and the frames already give the spelling;
- saved voices of known people: needs a store of voice prints, and names come
  from the picture;
- cleaning the echo between the microphone and the call: no recording at hand
  has them on separate tracks;
- marking words the model is not sure of: our Parakeet runtime does not give
  this number out;
- removing "um" and "uh": our transcripts have almost none.

## 2026-12-30: stereo from call apps, one channel instead of the mix

Call apps shift the phase of one channel, and the sum of the two blurs speech.
Simulated on three sets, the mix against one channel: English 14.3 and 11.1,
Russian 6.6 and 6.4, podcast 8.2 and 8.4. Taken, because it helps or does no
harm. The gain on real calls is small.

The guess that one channel holds the microphone and the other the call was
checked on two real recordings and is wrong: both hold the same sound.

## 2026-12-30: levelling the loudness first (refused)

ffmpeg `dynaudnorm` before Parakeet, without and with it: English 11.3 and 5.7,
Russian 5.2 and 5.5, podcast 8.4 and 8.2, meeting 16.9 and 18.2. The English
gain comes from one quiet clip, and the second try of each remark (below) gives
the same without making the meeting worse.

## 2026-12-30: second try of each remark for Parakeet (taken)

On a whole recording Parakeet drops sentences where the language changes. Each
remark is heard again on its own, and the second try is taken where it is
clearly better.

| Set             | Whole pass | Each remark alone | Whole pass and second try |
| --------------- | ---------- | ----------------- | ------------------------- |
| Russian+English | 41.4       | 6.1               | 7.2                       |
| Russian+Greek   | 39.5       | 15.8              | 22.9                      |
| English         | 11.3       | 7.1               | 5.7                       |
| Russian         | 5.2        | 5.5               | 5.0                       |
| podcast         | 8.4        | 8.4               | 8.3                       |
| meeting         | 16.9       | 17.7              | 16.1                      |

Remarks alone look best on mixed speech, but on a real lesson and on dictation
they gave junk: "Yeah" and Polish words in place of short replies. So it was
refused.

## 2026-12-30: TinyASR (taken for some languages)

Good for its size (35 MB), but it takes one language. Against Whisper
`large-v3-turbo`: Turkish 6.8 and 26.1, Arabic 5.3 and 13.2, Japanese 8.9 and
17.4, Hebrew 22.9 and 47.5, Hindi 14.8 and 52.1. So Whisper stays only for the
languages TinyASR lacks.

Not taken as the main model for what Parakeet knows: Russian podcast 9.8
against 7.8, English 7.3 against 4.7, meeting 24.7 against 16.9. With
`--language ru` it writes English terms, but lost 3 of 5 whole English
sentences.
