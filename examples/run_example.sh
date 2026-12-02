#!/usr/bin/env bash
# Example: generate a 40 s test video, then cut a vertical clip from it.
# Run from the repo root:  bash examples/run_example.sh
set -e
cd "$(dirname "$0")/.."

# 1. Make a landscape test source (1280x720, 30 fps, with audio).
ffmpeg -y -hide_banner -loglevel error \
  -f lavfi -i testsrc=size=1280x720:rate=30:duration=40 \
  -f lavfi -i sine=frequency=440:duration=40 \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest test_input.mp4

# 2. Cut seconds 12-32 into a vertical clip with captions, hook cover & zoom.
vertclip test_input.mp4 \
  --start 12 --end 32 \
  --captions examples/captions.srt \
  --hook "Wait for it..." \
  --zoom \
  --output clip.mp4

# 3. Verify the result.
ffprobe -v error -select_streams v:0 \
  -show_entries stream=width,height,duration,codec_name \
  -of default=noprint_wrappers=1 clip.mp4
