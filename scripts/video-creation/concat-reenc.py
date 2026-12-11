#!/usr/bin/env python3
"""
Concatenate all .mkv files in a directory.
Reads video/audio settings from the first file (sorted alphabetically),
keeps the first file's video stream untouched (-c:v copy), re-encodes
the remaining videos to match, and encodes the joined audio cleanly once.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

# Adjust quality/speed defaults for re-encoded video files (files 2..N)
DEFAULT_CRF = "23"
DEFAULT_PRESET = "medium"
DEFAULT_AUDIO_BITRATE = "128k"

VIDEO_ENCODERS = {
    "h264": "libx264",
    "hevc": "libx265",
    "vp8": "libvpx",
    "vp9": "libvpx-vp9",
    "av1": "libsvtav1",
    "mpeg4": "mpeg4",
    "mpeg2video": "mpeg2video",
}

AUDIO_ENCODERS = {
    "aac": "aac",
    "opus": "libopus",
    "mp3": "libmp3lame",
    "vorbis": "libvorbis",
    "flac": "flac",
    "ac3": "ac3",
    "eac3": "eac3",
}

H264_PROFILES = {
    "Baseline": "baseline",
    "Constrained Baseline": "baseline",
    "Main": "main",
    "High": "high",
    "High 10": "high10",
    "High 4:2:2": "high422",
    "High 4:4:4 Predictive": "high444",
}

LOSSLESS_AUDIO = {"flac", "alac", "wavpack"}


def run_cmd(cmd: list[str], capture: bool = False) -> subprocess.CompletedProcess:
    """Run a subprocess and exit cleanly on failure."""
    result = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
    )
    if result.returncode != 0:
        print(f"\nError running command:\n  {' '.join(cmd)}", file=sys.stderr)
        if capture and result.stderr:
            print(result.stderr, file=sys.stderr)
        sys.exit(result.returncode)
    return result


def probe_file(filepath: Path) -> dict:
    """Return video, audio, and duration metadata from ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        str(filepath),
    ]
    res = run_cmd(cmd, capture=True)
    data = json.loads(res.stdout)
    streams = data.get("streams", [])

    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = data.get("format", {}).get("duration")
    return {"video": video, "audio": audio, "duration": duration}


def parse_fps(video_stream: dict) -> str:
    """Pick a sane framerate string (avoids 1000/1 VFR timebase artifacts)."""
    def to_float(rate: str | None) -> float:
        if not rate or rate in ("0/0", "N/A"):
            return 0.0
        parts = rate.split("/")
        if len(parts) == 2 and float(parts[1]) != 0:
            return float(parts[0]) / float(parts[1])
        return float(parts[0])

    r_rate = video_stream.get("r_frame_rate")
    avg_rate = video_stream.get("avg_frame_rate")

    if 0 < to_float(r_rate) <= 240:
        return r_rate
    if 0 < to_float(avg_rate) <= 240:
        return avg_rate
    return "30"


def video_encoder_flags(ref: dict) -> list[str]:
    """Return quality, preset, and compatibility flags for the chosen video encoder."""
    encoder = ref["v_encoder"]
    flags: list[str] = []

    if encoder == "libx264":
        flags += ["-crf", DEFAULT_CRF, "-preset", DEFAULT_PRESET]
        if ref.get("v_profile"):
            flags += ["-profile:v", ref["v_profile"]]
        if ref.get("v_level"):
            flags += ["-level:v", ref["v_level"]]
        if ref.get("has_b_frames") == 0:
            flags += ["-bf", "0"]
    elif encoder == "libx265":
        flags += ["-crf", DEFAULT_CRF, "-preset", DEFAULT_PRESET]
    elif encoder == "libsvtav1":
        flags += ["-crf", DEFAULT_CRF, "-preset", "6"]
    elif encoder == "libvpx-vp9":
        flags += ["-crf", DEFAULT_CRF, "-b:v", "0"]

    return flags


def extract_reference_settings(first_file: Path) -> dict:
    """Read target encoding parameters from the first MKV file."""
    info = probe_file(first_file)
    v = info["video"]
    a = info["audio"]

    if not v:
        print(f"Error: First file '{first_file}' has no video stream.", file=sys.stderr)
        sys.exit(1)

    v_codec = v.get("codec_name", "h264")
    v_encoder = VIDEO_ENCODERS.get(v_codec, v_codec)
    sar = v.get("sample_aspect_ratio")
    if not sar or sar in ("0:1", "N/A"):
        sar = "1:1"

    level_raw = v.get("level")
    v_level = None
    if v_codec == "h264" and isinstance(level_raw, int) and 10 <= level_raw <= 62:
        v_level = f"{level_raw // 10}.{level_raw % 10}"

    settings = {
        "v_codec": v_codec,
        "v_encoder": v_encoder,
        "v_profile": H264_PROFILES.get(v.get("profile")) if v_codec == "h264" else None,
        "v_level": v_level,
        "has_b_frames": v.get("has_b_frames"),
        "width": int(v["width"]),
        "height": int(v["height"]),
        "pix_fmt": v.get("pix_fmt", "yuv420p"),
        "fps": parse_fps(v),
        "sar": sar,
        "has_audio": a is not None,
    }

    if a:
        a_codec = a.get("codec_name", "aac")
        a_encoder = AUDIO_ENCODERS.get(a_codec, a_codec)
        a_bitrate = a.get("bit_rate")
        settings.update({
            "a_codec": a_codec,
            "a_encoder": a_encoder,
            "sample_rate": str(a.get("sample_rate", "48000")),
            "channels": str(a.get("channels", "2")),
            "a_bitrate": str(a_bitrate) if a_bitrate and str(a_bitrate).isdigit() else DEFAULT_AUDIO_BITRATE,
        })

    return settings


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Match all .mkv files in a directory to the first file's settings and concatenate them."
    )
    parser.add_argument(
        "dir",
        nargs="?",
        default=".",
        help="Working directory containing .mkv files (default: '.')",
    )
    parser.add_argument(
        "-o", "--output",
        default=None,
        help="Output file path (default: <dir>/concatenated.mkv)",
    )
    args = parser.parse_args()

    work_dir = Path(args.dir).resolve()
    if not work_dir.is_dir():
        print(f"Error: Directory not found: {work_dir}", file=sys.stderr)
        sys.exit(1)

    output_path = Path(args.output).resolve() if args.output else (work_dir / "concatenated.mkv")

    mkv_files = sorted(
        (
            p for p in work_dir.iterdir()
            if p.is_file() and p.suffix.lower() == ".mkv" and p.resolve() != output_path
        ),
        key=lambda p: p.name.lower(),
    )

    if len(mkv_files) < 2:
        print(f"Found {len(mkv_files)} .mkv file(s) in '{work_dir}'. Need at least 2 to concatenate.")
        sys.exit(1)

    first_file = mkv_files[0]
    ref = extract_reference_settings(first_file)

    print(f"Found {len(mkv_files)} files in '{work_dir}'")
    print(f"Reference (file 1): {first_file.name}")
    print(
        f"  Video: {ref['v_codec']} (-> {ref['v_encoder']}), "
        f"{ref['width']}x{ref['height']}, {ref['fps']} fps, {ref['pix_fmt']}"
        + (f", profile={ref['v_profile']}" if ref["v_profile"] else "")
        + (f", level={ref['v_level']}" if ref["v_level"] else "")
    )
    if ref["has_audio"]:
        print(
            f"  Audio: {ref['a_codec']} (-> {ref['a_encoder']}), "
            f"{ref['sample_rate']} Hz, {ref['channels']} ch"
        )
    else:
        print("  Audio: none")
    print()

    with tempfile.TemporaryDirectory(dir=work_dir, prefix=".concat_tmp_") as tmp:
        tmp_dir = Path(tmp)
        prepared_files: list[Path] = []

        # 1. File 1: copy video untouched, decode audio to uncompressed PCM
        first_out = tmp_dir / "part_0000.mkv"
        print(f"[1/{len(mkv_files)}] Preparing '{first_file.name}' (copying video, PCM audio)...")
        cmd_first = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-stats",
            "-i", str(first_file),
            "-map", "0:v:0",
            "-c:v", "copy",
        ]
        if ref["has_audio"]:
            cmd_first += [
                "-map", "0:a:0",
                "-af", f"aresample={ref['sample_rate']}:async=1,asetpts=N/SR/TB",
                "-c:a", "pcm_s16le",
                "-ar", ref["sample_rate"],
                "-ac", ref["channels"],
            ]
        else:
            cmd_first += ["-an"]
        cmd_first += ["-avoid_negative_ts", "make_zero", str(first_out)]
        run_cmd(cmd_first)
        prepared_files.append(first_out)

        # Video filter for files 2..N
        w, h = ref["width"], ref["height"]
        vf = (
            f"fps={ref['fps']},"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
            f"setsar={ref['sar'].replace(':', '/')}"
        )

        # 2. Re-encode remaining videos to match file 1; audio to uncompressed PCM
        for idx, fn in enumerate(mkv_files[1:], start=2):
            out_part = tmp_dir / f"part_{idx - 1:04d}.mkv"
            print(f"[{idx}/{len(mkv_files)}] Re-encoding '{fn.name}'...")

            cur_info = probe_file(fn)
            cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-stats", "-i", str(fn)]

            if ref["has_audio"]:
                if cur_info["audio"]:
                    cmd += [
                        "-map", "0:v:0", "-map", "0:a:0",
                        "-af", f"aresample={ref['sample_rate']}:async=1,asetpts=N/SR/TB",
                    ]
                else:
                    print(f"    (no audio stream found in '{fn.name}', generating silence)")
                    silence_input = ["-f", "lavfi"]
                    if cur_info["duration"]:
                        silence_input += ["-t", str(cur_info["duration"])]
                    silence_input += ["-i", f"anullsrc=r={ref['sample_rate']}"]
                    cmd += silence_input + ["-map", "0:v:0", "-map", "1:a:0"]
                    if not cur_info["duration"]:
                        cmd += ["-shortest"]
            else:
                cmd += ["-map", "0:v:0", "-an"]

            cmd += [
                "-vf", vf,
                "-c:v", ref["v_encoder"],
                "-pix_fmt", ref["pix_fmt"],
                *video_encoder_flags(ref),
            ]

            if ref["has_audio"]:
                cmd += [
                    "-c:a", "pcm_s16le",
                    "-ar", ref["sample_rate"],
                    "-ac", ref["channels"],
                ]

            cmd += ["-avoid_negative_ts", "make_zero", str(out_part)]
            run_cmd(cmd)
            prepared_files.append(out_part)

        # 3. Concatenate: copy video, encode continuous PCM audio ONCE to target codec
        concat_list = tmp_dir / "concat_list.txt"
        with concat_list.open("w", encoding="utf-8") as f:
            for part in prepared_files:
                f.write(f"file '{part.name}'\n")

        print(f"\nConcatenating {len(prepared_files)} parts into '{output_path}'...")
        concat_cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-stats",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_list),
            "-c:v", "copy",
        ]
        if ref["has_audio"]:
            concat_cmd += [
                "-af", f"aresample={ref['sample_rate']}:async=1:first_pts=0,asetpts=N/SR/TB",
                "-c:a", ref["a_encoder"],
                "-ar", ref["sample_rate"],
                "-ac", ref["channels"],
            ]
            if ref["a_codec"] not in LOSSLESS_AUDIO and not ref["a_codec"].startswith("pcm_"):
                concat_cmd += ["-b:a", ref["a_bitrate"]]
        else:
            concat_cmd += ["-an"]

        concat_cmd += ["-avoid_negative_ts", "make_zero", str(output_path)]
        run_cmd(concat_cmd)

    print(f"Done! Output saved to: {output_path}")


if __name__ == "__main__":
    main()