#!/usr/bin/env python3
"""
Video clipping tool using ffmpeg.

Usage:
    python clip_video.py -i input.mp4 -s 00:01:00 -e 00:02:30 -o output.mp4
    python clip_video.py -i input.mp4 -s 30 -d 60 -o output.mp4
"""

import argparse
import subprocess
import sys
import os


def parse_time(time_str):
    """Parse time string to seconds. Accepts seconds (int/float) or HH:MM:SS format."""
    try:
        return float(time_str)
    except ValueError:
        parts = time_str.split(":")
        if len(parts) == 3:
            h, m, s = parts
            return int(h) * 3600 + int(m) * 60 + float(s)
        elif len(parts) == 2:
            m, s = parts
            return int(m) * 60 + float(s)
        raise ValueError(f"Invalid time format: {time_str}. Use seconds or HH:MM:SS.")


def clip_video(input_path, output_path, start, end=None, duration=None):
    """
    Clip a video using ffmpeg.

    Args:
        input_path: Path to input video file.
        output_path: Path for output clipped video.
        start: Start time in seconds.
        end: End time in seconds (mutually exclusive with duration).
        duration: Duration in seconds (mutually exclusive with end).
    """
    if not os.path.isfile(input_path):
        print(f"Error: Input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    if end is not None and duration is not None:
        print("Error: Specify either --end or --duration, not both.", file=sys.stderr)
        sys.exit(1)

    if end is None and duration is None:
        print("Error: Specify either --end or --duration.", file=sys.stderr)
        sys.exit(1)

    if end is not None:
        duration = end - start
        if duration <= 0:
            print("Error: End time must be after start time.", file=sys.stderr)
            sys.exit(1)

    cmd = [
        "ffmpeg",
        "-ss", str(start),
        "-i", input_path,
        "-t", str(duration),
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        "-y",
        output_path,
    ]

    print(f"Clipping: {input_path}")
    print(f"  Start:    {start}s")
    print(f"  Duration: {duration}s")
    print(f"  Output:   {output_path}")

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print("ffmpeg error:", file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        sys.exit(1)

    print("Done.")


def main():
    parser = argparse.ArgumentParser(
        description="Clip a segment from a video file using ffmpeg."
    )
    parser.add_argument("-i", "--input", required=True, help="Input video file path")
    parser.add_argument("-o", "--output", required=True, help="Output video file path")
    parser.add_argument(
        "-s", "--start", required=True,
        help="Start time (seconds or HH:MM:SS)"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "-e", "--end",
        help="End time (seconds or HH:MM:SS)"
    )
    group.add_argument(
        "-d", "--duration",
        help="Duration of clip (seconds or HH:MM:SS)"
    )

    args = parser.parse_args()

    start = parse_time(args.start)
    end = parse_time(args.end) if args.end else None
    duration = parse_time(args.duration) if args.duration else None

    clip_video(args.input, args.output, start, end=end, duration=duration)


if __name__ == "__main__":
    main()
