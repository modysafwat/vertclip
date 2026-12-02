"""Build and run the ffmpeg pipeline.

Pipeline (single ffmpeg invocation)::

    [0:v] trim + fps=30
      ├─ background: scale-to-fill 1080x1920, crop, heavy blur
      └─ foreground: scale-to-fit 1080x1920 (pillarboxed if landscape)
    overlay centred  → [base]
      ├─ (optional) cover: first frame frozen 1 s + big hook text
      └─ (optional) zoom: slow push-in via zoompan
    concat cover + main  → captions (drawtext, segment-local) → x264

Proven rules baked in (learned the hard way from real clip work):

* ``zoompan`` uses ``fps=30`` — ``fps=60`` silently breaks captions and
  truncates the video stream a couple of seconds early.
* every ``drawtext`` window is segment-local (times relative to the cut
  start, shifted by the cover duration when a cover is present).
* captions sit in a lower band and never cover the main action.
* a labelled output can be consumed only ONCE — a second reference to
  the same label silently rebinds it to the raw input stream, so shared
  frames go through an explicit ``split``.
* audio is trimmed to the cut with ``atrim`` (never stream-copied:
  that would carry the full source audio under a short video) and
  delayed by the cover length when a cover is present.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .srt import Caption, load_captions, localize_captions, wrap_text

TARGET_W = 1080
TARGET_H = 1920
FPS = 30
# Background blur is applied at half resolution (see render.py):
# sigma 20 at 540x960 looks like sigma 40 at 1080x1920, at a fraction
# of the memory/CPU — a full-res sigma-40 gblur can OOM small machines.
CAPTION_FONTSIZE = 64
CAPTION_WRAP_WIDTH = 26
HOOK_FONTSIZE = 120
HOOK_WRAP_WIDTH = 14
COVER_SECONDS = 1.0
ZOOM_MAX = 1.10
ZOOM_RATE = 0.0006  # zoom gained per frame (subtle push-in)

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
]


class VertclipError(RuntimeError):
    """A user-facing vertclip failure."""


def _which_or_raise(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise VertclipError(
            f"{name} not found on PATH — please install ffmpeg (https://ffmpeg.org)"
        )
    return path


def probe(path: str | Path) -> dict:
    """Return width, height, duration and audio presence for *path*."""
    ffprobe = _which_or_raise("ffprobe")
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "stream=codec_type,width,height",
        "-show_entries", "format=duration",
        "-of", "json",
        str(path),
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    except subprocess.CalledProcessError as exc:
        raise VertclipError(f"ffprobe failed on {path}: {exc.stderr.strip()}") from exc
    data = json.loads(out)
    video = next(
        (s for s in data.get("streams", []) if s.get("codec_type") == "video"), None
    )
    if video is None:
        raise VertclipError(f"no video stream found in {path}")
    return {
        "width": int(video["width"]),
        "height": int(video["height"]),
        "duration": float(data["format"]["duration"]),
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
    }


def find_font(explicit: str | Path | None) -> tuple[str, str]:
    """Return (kind, value) for drawtext: ("file", path) or ("name", pattern)."""
    if explicit:
        return ("file", str(explicit))
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return ("file", candidate)
    return ("name", "DejaVu Sans")


def _drawtext_font_param(font: tuple[str, str]) -> str:
    kind, value = font
    if kind == "file":
        return f"fontfile='{value}'"
    return f"font='{value}'"


def _write_text_file(tmpdir: Path, name: str, text: str) -> Path:
    path = tmpdir / name
    path.write_text(text, encoding="utf-8")
    return path


def build_filtergraph(
    *,
    start: float,
    end: float,
    captions: list[Caption],
    hook: str | None,
    zoom: bool,
    font: tuple[str, str],
    tmpdir: Path,
) -> tuple[str, bool]:
    """Build the ``-filter_complex`` graph.

    Returns ``(filtergraph, has_audio_filter)`` — the audio filter is only
    needed when a cover is present (audio must be delayed by its length).
    """
    duration = end - start
    has_cover = hook is not None
    cover_offset = COVER_SECONDS if has_cover else 0.0
    font_param = _drawtext_font_param(font)

    parts: list[str] = []
    # 1. Cut the segment and normalise to 30 fps.
    parts.append(
        f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS,fps={FPS}[v0]"
    )
    # 2. Blurred-fill background + pillarboxed foreground, overlaid centred.
    parts.append("[v0]split=2[bg_in][fg_in]")
    parts.append(
        f"[bg_in]scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=increase,"
        f"crop={TARGET_W}:{TARGET_H},"
        # Blur at half resolution: far less memory/CPU, same look
        # (sigma 20 at 540x960 ≈ sigma 40 at 1080x1920).
        f"scale=540:960,gblur=sigma=20,scale={TARGET_W}:{TARGET_H}[bg]"
    )
    parts.append(
        f"[fg_in]scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=decrease[fg]"
    )
    parts.append(f"[bg][fg]overlay=(W-w)/2:(H-h)/2[base]")

    # A labelled output can be consumed only ONCE in a filtergraph —
    # referencing [base] twice silently rebinds the second use to the raw
    # input stream.  Split it when both the cover and the main video need it.
    if has_cover:
        parts.append("[base]split=2[base_c][base_m]")
        cover_in, main_in = "[base_c]", "[base_m]"
    else:
        cover_in, main_in = "[base]", "[base]"

    # 3a. Optional cover: first frame frozen for 1 s with the hook text.
    if has_cover:
        hook_text = wrap_text(hook, width=HOOK_WRAP_WIDTH, max_lines=3)
        hook_file = _write_text_file(tmpdir, "hook.txt", hook_text)
        cover_frames = int(COVER_SECONDS * FPS)
        parts.append(
            f"{cover_in}"
            f"select='eq(n,0)',loop=loop={cover_frames - 1}:size=1:start=0,"
            f"setpts=N/{FPS}/TB,fps={FPS},settb=AVTB,format=yuv420p,setsar=1,"
            f"drawtext=textfile='{hook_file}':{font_param}:"
            f"fontsize={HOOK_FONTSIZE}:fontcolor=white:borderw=4:bordercolor=black:"
            f"box=1:boxcolor=black@0.55:boxborderw=30:"
            f"x=(w-text_w)/2:y=(h-text_h)/2[cover]"
        )

    # 3b. Main video: optional slow push-in. zoompan MUST run at fps=30 —
    # fps=60 silently breaks captions and ends the video stream early.
    if zoom:
        parts.append(
            f"{main_in}"
            f"zoompan=z='min(1+{ZOOM_RATE}*on,{ZOOM_MAX})':d=1:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"s={TARGET_W}x{TARGET_H}:fps={FPS},settb=AVTB,fps={FPS},format=yuv420p,setsar=1[main]"
        )
        main_label = "[main]"
    else:
        main_label = main_in

    # 4. Prepend the cover (video only; audio is delayed separately).
    if has_cover:
        parts.append(f"[cover]{main_label}concat=n=2:v=1:a=0[vcat]")
        video_label = "[vcat]"
    else:
        video_label = main_label

    # 5. Captions, segment-local (shifted past the cover when present).
    current = video_label
    for i, caption in enumerate(captions):
        text_file = _write_text_file(tmpdir, f"cap{i}.txt", caption.text)
        lines = caption.text.count("\n") + 1
        # Lower band, sized to the line count so text never covers the action.
        y = TARGET_H - (108 + 80 * lines)
        enable_start = caption.start + cover_offset
        enable_end = caption.end + cover_offset
        parts.append(
            f"{current}"
            f"drawtext=textfile='{text_file}':{font_param}:"
            f"fontsize={CAPTION_FONTSIZE}:fontcolor=white:"
            f"borderw=3:bordercolor=black:"
            f"box=1:boxcolor=black@0.55:boxborderw=24:"
            f"x=(w-text_w)/2:y={y}:"
            f"enable='between(t,{enable_start:.3f},{enable_end:.3f})'[cap{i}]"
        )
        current = f"[cap{i}]"

    parts.append(f"{current}format=yuv420p[vout]")
    return ";".join(parts), has_cover


def render(
    *,
    input_path: Path,
    output_path: Path,
    start: float,
    end: float,
    captions_path: Path | None,
    hook: str | None,
    zoom: bool,
    font: str | Path | None,
    crf: int,
    include_audio: bool,
    verbose: bool = False,
    dry_run: bool = False,
) -> dict:
    """Run the full pipeline. Returns a summary dict (also used by tests)."""
    ffmpeg = _which_or_raise("ffmpeg")
    info = probe(input_path)
    if start < 0:
        raise VertclipError("--start must be >= 0")
    if start >= info["duration"]:
        raise VertclipError(
            f"--start {start}s is past the end of the input ({info['duration']:.1f}s)"
        )
    if end is None:
        end = info["duration"]
    if end <= start:
        raise VertclipError("--end must be greater than --start")
    end = min(end, info["duration"])
    duration = end - start

    captions: list[Caption] = []
    if captions_path is not None:
        if not captions_path.exists():
            raise VertclipError(f"captions file not found: {captions_path}")
        captions = localize_captions(load_captions(captions_path), start, duration)

    has_audio = include_audio and info["has_audio"]
    font_choice = find_font(font)

    with tempfile.TemporaryDirectory(prefix="vertclip-") as tmp:
        tmpdir = Path(tmp)
        filtergraph, needs_audio_delay = build_filtergraph(
            start=start,
            end=end,
            captions=captions,
            hook=hook,
            zoom=zoom,
            font=font_choice,
            tmpdir=tmpdir,
        )
        # Audio must be trimmed to the segment too: stream-copying 0:a
        # would carry the FULL source audio (e.g. 40 s) under a 20 s video.
        # Always trim + re-encode to AAC; delay by the cover when present.
        if has_audio:
            audio_chain = (
                f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS"
            )
            if needs_audio_delay:
                audio_chain += f",adelay={int(COVER_SECONDS * 1000)}:all=1"
            audio_chain += "[aout]"
            filtergraph += ";" + audio_chain

        cmd: list[str] = [
            ffmpeg, "-y", "-hide_banner",
            "-i", str(input_path),
            "-filter_complex", filtergraph,
            "-map", "[vout]",
        ]
        if has_audio:
            cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
        cmd += [
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-movflags", "+faststart",
            str(output_path),
        ]

        if verbose or dry_run:
            print("ffmpeg command:")
            print(" ".join(cmd))
        if dry_run:
            return {"command": cmd, "duration": duration, "captions": len(captions)}

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            tail = "\n".join(result.stderr.strip().splitlines()[-25:])
            raise VertclipError(f"ffmpeg failed:\n{tail}")

    out_info = probe(output_path)
    return {
        "output": str(output_path),
        "width": out_info["width"],
        "height": out_info["height"],
        "duration": out_info["duration"],
        "has_audio": out_info["has_audio"],
        "segment_duration": duration,
        "cover_seconds": COVER_SECONDS if hook else 0.0,
        "captions": len(captions),
    }
