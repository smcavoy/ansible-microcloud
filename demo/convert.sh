#!/usr/bin/env bash
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Convert the recording of the demo to a GIF and an MP4 of 1280 x 720. The two files stay out of git.
#   demo/convert.sh [the .cast file]
# It needs agg (https://github.com/asciinema/agg) and ffmpeg. AGG names the agg program when it is not in PATH.
# When DEMO_PRIVATE_WORDS holds a regular expression, the script stops when the recording has a match:
#   DEMO_PRIVATE_WORDS='myhost|example\.org' demo/convert.sh
set -eu
cast="${1:-$(cd "$(dirname "$0")" && pwd)/microcloud-demo.cast}"
out="${cast%.cast}"

if [ -n "${DEMO_PRIVATE_WORDS:-}" ] && grep -n -i -o -E ".{0,30}(${DEMO_PRIVATE_WORDS}).{0,30}" "$cast"; then
  echo "convert.sh: the recording has a private word. Record again." >&2
  exit 1
fi

# Each pause without output becomes 2 seconds at most.
"${AGG:-agg}" --quiet --idle-time-limit 2 --font-size 17 --theme asciinema --last-frame-duration 3 "$cast" "$out.gif"
ffmpeg -loglevel error -y -i "$out.gif" \
  -vf "fps=15,scale=-2:720:flags=lanczos,pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x121314" \
  -c:v libx264 -crf 20 -pix_fmt yuv420p -movflags +faststart "$out.mp4"
echo "$out.mp4: $(ffprobe -v error -show_entries format=duration -of csv=p=0 "$out.mp4") seconds"
