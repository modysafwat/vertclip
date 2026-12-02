"""Parse ``.srt`` subtitle files and localise captions to a clip segment.

Captions are stored with absolute (source-timeline) timestamps.  Before
rendering, :func:`localize_captions` converts them to times relative to the
start of the cut segment, so every ``drawtext`` window is segment-local —
a caption never leaks outside the segment it belongs to.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass
from pathlib import Path

# e.g. 00:00:12,500 --> 00:00:15,000
TIME_RE = re.compile(
    r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)"
)


@dataclass
class Caption:
    """One subtitle cue."""

    index: int
    start: float  # seconds (absolute, or segment-local after localising)
    end: float  # seconds
    text: str


def _to_seconds(hours: str, minutes: str, seconds: str, millis: str) -> float:
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000.0


def load_captions(path: str | Path) -> list[Caption]:
    """Load and time-sort all cues from an ``.srt`` file."""
    text = Path(path).read_text(encoding="utf-8-sig")
    captions: list[Caption] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if len(lines) < 3:
            continue
        match = TIME_RE.match(lines[1])
        if not match:
            continue
        start = _to_seconds(*match.groups()[:4])
        end = _to_seconds(*match.groups()[4:])
        if end <= start:
            continue
        index = int(lines[0]) if lines[0].isdigit() else len(captions) + 1
        # Join multi-line cues with a space; wrapping happens later.
        captions.append(Caption(index=index, start=start, end=end, text=" ".join(lines[2:])))
    captions.sort(key=lambda caption: caption.start)
    return captions


def wrap_text(text: str, width: int = 26, max_lines: int = 3) -> str:
    """Wrap caption text so it fits a 1080 px wide frame at 64 pt.

    Long words are kept whole (no mid-word breaks) and the result is
    capped at ``max_lines`` lines.
    """
    lines = textwrap.wrap(
        text, width=width, break_long_words=False, break_on_hyphens=False
    )
    return "\n".join(lines[:max_lines])


def localize_captions(
    captions: list[Caption],
    start: float,
    duration: float,
    width: int = 26,
) -> list[Caption]:
    """Convert absolute captions to segment-local times.

    ``start`` is where the cut begins in the source; ``duration`` is the
    segment length.  Cues outside the segment are dropped and cues that
    straddle an edge are clamped to the segment.
    """
    localised: list[Caption] = []
    for caption in captions:
        local_start = max(0.0, caption.start - start)
        local_end = min(duration, caption.end - start)
        if local_end <= 0 or local_start >= duration or local_end <= local_start:
            continue
        localised.append(
            Caption(
                index=caption.index,
                start=local_start,
                end=local_end,
                text=wrap_text(caption.text, width=width),
            )
        )
    return localised
