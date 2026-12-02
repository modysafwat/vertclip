# vertclip

Cut vertical 9:16 video clips with animated captions — a small, focused
command-line tool built on **ffmpeg**.

Give it a video, a start/end time and (optionally) an `.srt` file, and it
produces a `1080x1920` clip ready for TikTok, YouTube Shorts or Reels:
landscape sources are pillarboxed over a blurred fill, captions render big
and readable in a lower band, and an optional 1-second cover frame puts
your hook text on screen before the action starts.

## Features

- **Cut by time** — `--start` / `--end` in seconds.
- **Vertical output** — always `1080x1920` (9:16), 30 fps, H.264 + AAC.
- **Blurred-fill pillarbox** — landscape sources fill the frame with a
  blurred copy of themselves behind the video, instead of black bars.
- **Big readable captions** — from an `.srt` file, rendered with
  `drawtext` in a lower band that never covers the main action. Timing is
  segment-local, so a caption can never leak outside the cut.
- **Cover freeze frame** — `--hook "Wait for it..."` freezes the first
  frame for 1 second with your hook text in large type (Shorts use a
  mid-video frame as the thumbnail, so this frame becomes the thumbnail).
- **Subtle zoom** — `--zoom` adds a slow push-in. The zoom uses
  `zoompan` at `fps=30`: `fps=60` silently breaks captions and truncates
  the video stream, so it is never used here.
- **Audio carried over** — the segment's audio is trimmed to the cut
  and encoded as AAC 192k; with a cover it is delayed exactly 1 s so
  picture and sound stay in sync.

## Requirements

- Python 3.9+
- `ffmpeg` and `ffprobe` on your `PATH` (the tool shells out to them)

## Install

```bash
pip install .
# or, for development:
pip install -e .
```

That installs the `vertclip` command. No Python dependencies beyond the
standard library.

## Usage

```bash
vertclip INPUT --start 12 --end 32 --captions captions.srt \
    --hook "Hook text here" --output clip.mp4
```

| Option | What it does |
| --- | --- |
| `INPUT` | source video file |
| `--start`, `--end` | cut window in seconds (`--end` defaults to the end of the input) |
| `--captions FILE` | `.srt` subtitles, rendered big in the lower band |
| `--hook TEXT` | adds a 1 s cover freeze frame with this text at the start |
| `--zoom` | subtle slow push-in over the clip |
| `--output`, `-o` | output file (default: `<input-stem>_clip.mp4`) |
| `--font FILE` | TTF font for captions/hook (default: DejaVu Sans Bold if installed) |
| `--crf N` | x264 quality, lower is better (default: 20) |
| `--no-audio` | drop the audio track |
| `--dry-run` | print the ffmpeg command without running it |
| `--verbose` | print the ffmpeg command before running it |

### Examples

Basic cut, no captions:

```bash
vertclip gameplay.mp4 --start 45 --end 70 --output moment.mp4
```

Full clip with captions, hook cover and zoom:

```bash
vertclip gameplay.mp4 --start 12 --end 32 \
    --captions captions.srt \
    --hook "Wait for it..." \
    --zoom \
    --output clip.mp4
```

See a ready-made run (it generates its own test video first):

```bash
bash examples/run_example.sh
```

## How captions work

Captions come from a standard `.srt` file with absolute timestamps:

```srt
1
00:00:12,500 --> 00:00:15,000
Wait for it...

2
00:00:15,500 --> 00:00:19,000
This is the moment everyone missed
```

`vertclip` converts each cue to a time relative to the cut start, wraps
the text to fit the frame, and renders it with one `drawtext` filter per
cue, each enabled only inside its own window (`between(t, start, end)`).
Cues outside the cut are dropped; cues straddling an edge are clamped.

## How it works (pipeline)

```
[0:v] trim + fps=30
  ├─ background: scale-to-fill 1080x1920, crop, gblur
  └─ foreground: scale-to-fit 1080x1920
overlay centred → [base]
  ├─ (optional) cover: first frame frozen 1 s + hook text
  └─ (optional) zoom: zoompan at fps=30
concat → captions (drawtext) → libx264
```

Audio: the segment's audio is trimmed to the cut and encoded as AAC
192k; with a cover it is delayed 1 s to stay in sync.

## Development

```bash
pip install -e .
python -m pytest tests/ -q
```

## Contributing

Issues and pull requests are welcome. Please keep the tool dependency-free
(stdlib + ffmpeg only) and add a test for any new caption logic.

## License

MIT — see [LICENSE](LICENSE).
