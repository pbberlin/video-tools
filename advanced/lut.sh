

if 0; then
    # test in mpv
    mpv --vf=lavfi="[lut3d=Action6_DLogM_to_Rec709.cube]" input.MP4
fi
    

#    LUT for color/gamma transform: 
#    write tags into the file header. No effect on how FFmpeg converts pixels.
#       -color_primaries bt709 
#       -color_trc bt709 
#       -colorspace bt709 


# -c:v libx264 -pix_fmt yuv420p       convert to  8-bit - for compatible playback 
# -c:v libx265 -pix_fmt yuv420p10le   keeps      10-bit - for additional editing

# -color_primaries/trc/space bt709    writing Rec.709-Farb-Tags into file, for color rendering in macOS/QuickTime and Browser

# apply only 50%
# -vf "lut3d=Action6_DLogM_to_Rec709.cube,split[orig][look];[look]lut3d=Mein_FilmLook.cube[l];[orig][l]blend=all_mode=normal:all_opacity=0.5"

ffmpeg -i input.MP4 \
  -vf "lut3d=file=Action6_DLogM_to_Rec709.cube:interp=tetrahedral" \
  -c:v libx264 -crf 18 -preset fast -pix_fmt yuv420p \
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 \
  -c:a copy -map_metadata 0 \
  graded.mp4


# applies to both 8-bit and 10-bit output
ffmpeg -i input.MP4 \
  -vf "lut3d=file=Action6_DLogM_to_Rec709.cube:interp=tetrahedral,scale=out_color_matrix=bt709:out_range=tv" \
  -c:v libx264 -crf 18 -preset fast -pix_fmt yuv420p \
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv \
  -c:a copy -map_metadata 0 \
  graded.mp4

