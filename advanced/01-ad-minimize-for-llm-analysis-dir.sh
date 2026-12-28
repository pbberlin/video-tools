x#!/bin/bash

# Step a
# re-encode for llm analysis
# ============================

dir="${1:-.}"
dir="${dir%/}"

echo "Converting dir '$dir' to minimalistic MP4 for LLM..."
echo ""

shopt -s nullglob nocaseglob

for fn in "${dir}"/*.mkv "${dir}"/*.mp4; do
    # skip converted
    [[ "$fn" == *-for-llm.* ]] && continue

    baseName="${fn%.*}"
    outf="${baseName}-for-llm.mp4"

    echo "  re-encoding '${fn}' -> '${outf}'..."

    ffmpeg -nostdin -hide_banner -loglevel warning -stats \
        -i "$fn" \
        -vf "fps=0.5,scale=480:-2" \
        -c:v libx264 -preset fast -crf 32 -bf 0 -pix_fmt yuv420p \
        -c:a aac -ac 1 -ar 24000 -b:a 32k \
        -movflags +faststart \
        "$outf"
done