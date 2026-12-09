#!/bin/bash


# Step a
# re-encode for llm analysis
# ============================


dir="$1"
# dir="${1:-.}"

if [[ -z "$dir" ]]; then
        echo "work dir - first arg - missing - assuming '.' "
        dir="."
        # exit 1
else
        echo "converting dir $dir to minimalistic "
        echo " "
fi

shopt -s nullglob nocaseglob



for fn in "${dir}"/*.mkv ; do
        baseName="${fn%.*}"
        outf="${baseName}-for-llm.mkv"
        echo "   re-encoding -${fn}- to ${outf}..."
        #  ffmpeg -i talkshow.mp4 -vf "fps=0.5,scale=480:-2" -c:v libx264 -crf 32 -ac 1 -b:a 32k klein.mp4
        ffmpeg    -i "$fn"        -vf "fps=0.5,scale=480:-2" -c:v libx264 -crf 32 -ac 1 -b:a 32k -level 6.2  -preset slow   \
        "$outf"
done


