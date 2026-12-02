"""Command-line interface for vertclip."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .render import VertclipError, render


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vertclip",
        description=(
            "Cut a vertical 9:16 clip (1080x1920) from a video, with optional "
            "animated captions, a slow zoom and a 1-second cover frame."
        ),
        epilog=(
            "Examples:\n"
            "  vertclip input.mp4 --start 12 --end 32 --output clip.mp4\n"
            "  vertclip input.mp4 --start 12 --end 32 --captions caps.srt \\\n"
            "      --hook 'Wait for it...' --zoom --output clip.mp4\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", type=Path, help="source video file")
    parser.add_argument(
        "--start", type=float, default=0.0,
        help="cut start in seconds (default: 0)",
    )
    parser.add_argument(
        "--end", type=float, default=None,
        help="cut end in seconds (default: end of input)",
    )
    parser.add_argument(
        "--captions", type=Path, default=None,
        help="SRT subtitle file; rendered big in the lower band",
    )
    parser.add_argument(
        "--hook", default=None,
        help="hook text: adds a 1 s cover freeze frame with this text at the start",
    )
    parser.add_argument(
        "--zoom", action="store_true",
        help="add a subtle slow push-in (zoompan at fps=30)",
    )
    parser.add_argument(
        "--output", "-o", type=Path, default=None,
        help="output file (default: <input-stem>_clip.mp4)",
    )
    parser.add_argument(
        "--font", type=Path, default=None,
        help="TTF font for captions/hook (default: DejaVu Sans Bold if found)",
    )
    parser.add_argument(
        "--crf", type=int, default=20,
        help="x264 quality, lower is better (default: 20)",
    )
    parser.add_argument(
        "--no-audio", action="store_true",
        help="drop the audio track",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="print the ffmpeg command without running it",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="print the ffmpeg command before running it",
    )
    parser.add_argument(
        "--version", action="version", version=f"vertclip {__version__}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.input.exists():
        print(f"error: input not found: {args.input}", file=sys.stderr)
        return 2

    output = args.output
    if output is None:
        output = args.input.with_name(f"{args.input.stem}_clip.mp4")

    try:
        summary = render(
            input_path=args.input,
            output_path=output,
            start=args.start,
            end=args.end,
            captions_path=args.captions,
            hook=args.hook,
            zoom=args.zoom,
            font=args.font,
            crf=args.crf,
            include_audio=not args.no_audio,
            verbose=args.verbose,
            dry_run=args.dry_run,
        )
    except VertclipError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        return 0

    print(f"done: {summary['output']}")
    print(f"  size: {summary['width']}x{summary['height']}")
    print(f"  duration: {summary['duration']:.2f}s "
          f"(segment {summary['segment_duration']:.2f}s"
          + (f" + {summary['cover_seconds']:.0f}s cover" if summary["cover_seconds"] else "")
          + ")")
    print(f"  audio: {'yes' if summary['has_audio'] else 'no'}")
    print(f"  captions rendered: {summary['captions']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
