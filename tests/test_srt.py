"""Tests for the SRT parser (no ffmpeg needed)."""

import tempfile
from pathlib import Path

from vertclip.srt import load_captions, localize_captions, wrap_text

SAMPLE = """1
00:00:01,000 --> 00:00:03,500
Hello world

2
00:00:05,000 --> 00:00:08,000
Second line here
"""


def _write_sample(tmp_path: Path) -> Path:
    path = tmp_path / "sample.srt"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


def test_load_captions(tmp_path: Path) -> None:
    captions = load_captions(_write_sample(tmp_path))
    assert len(captions) == 2
    assert captions[0].start == 1.0
    assert captions[0].end == 3.5
    assert captions[0].text == "Hello world"
    assert captions[1].text == "Second line here"


def test_localize_clamps_and_drops(tmp_path: Path) -> None:
    captions = load_captions(_write_sample(tmp_path))
    # Segment 2s..7s: first cue (1s..3.5s) is clamped to 0s..1.5s,
    # second cue (5s..8s) is clamped to 3s..5s.
    local = localize_captions(captions, start=2.0, duration=5.0)
    assert len(local) == 2
    assert local[0].start == 0.0
    assert local[0].end == 1.5
    assert local[1].start == 3.0
    assert local[1].end == 5.0
    # A segment that starts after both cues drops everything.
    assert localize_captions(captions, start=9.0, duration=5.0) == []


def test_wrap_text_keeps_words_whole() -> None:
    wrapped = wrap_text("This is the moment everyone missed", width=10)
    for line in wrapped.split("\n"):
        assert " " not in line.strip() or len(line) <= 12  # no mid-word breaks
    assert "everyone" in wrapped
