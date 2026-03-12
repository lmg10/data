"""
Viral moment detector: downloads a YouTube video, analyzes audio energy
and scene changes to find the most exciting segments, then clips them.
"""

import os
import json
import uuid
import subprocess
import numpy as np
from pathlib import Path
from scipy.signal import find_peaks, savgol_filter


DOWNLOADS_DIR = Path(__file__).parent / "downloads"
CLIPS_DIR = Path(__file__).parent / "clips"


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------

def download_video(url: str, progress_cb=None) -> Path:
    """Download a YouTube video with yt-dlp and return the local file path."""
    DOWNLOADS_DIR.mkdir(exist_ok=True)

    video_id = str(uuid.uuid4())[:8]
    out_template = str(DOWNLOADS_DIR / f"{video_id}.%(ext)s")

    cmd = [
        "yt-dlp",
        "-f", "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "--merge-output-format", "mp4",
        "-o", out_template,
        "--no-playlist",
        url,
    ]

    if progress_cb:
        progress_cb(5, "Downloading video…")

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp failed:\n{proc.stderr}")

    # Find the downloaded file
    matches = list(DOWNLOADS_DIR.glob(f"{video_id}.*"))
    if not matches:
        raise RuntimeError("Downloaded file not found after yt-dlp succeeded.")

    return matches[0]


# ---------------------------------------------------------------------------
# Audio analysis
# ---------------------------------------------------------------------------

def get_video_duration(video_path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(result.stdout)
    return float(info["format"]["duration"])


def extract_audio_samples(video_path: Path, sample_rate: int = 16000) -> np.ndarray:
    """Extract mono audio as float32 numpy array via ffmpeg pipe."""
    cmd = [
        "ffmpeg", "-i", str(video_path),
        "-f", "f32le",
        "-acodec", "pcm_f32le",
        "-ac", "1",
        "-ar", str(sample_rate),
        "-vn",
        "-",
    ]
    result = subprocess.run(cmd, capture_output=True)
    if not result.stdout:
        raise RuntimeError("ffmpeg produced no audio output.")
    return np.frombuffer(result.stdout, dtype=np.float32)


def compute_energy(audio: np.ndarray, sample_rate: int,
                   window_sec: float = 1.0, hop_sec: float = 0.25) -> tuple:
    """Return (energy_array, times_array) using RMS in sliding windows."""
    window = int(window_sec * sample_rate)
    hop = int(hop_sec * sample_rate)

    energies, times = [], []
    for i in range(0, len(audio) - window, hop):
        chunk = audio[i: i + window]
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        energies.append(rms)
        times.append(i / sample_rate + window_sec / 2)

    return np.array(energies, dtype=np.float32), np.array(times, dtype=np.float32)


def detect_scene_changes(video_path: Path) -> list:
    """Use ffmpeg's scene filter to detect visual cut times (seconds)."""
    cmd = [
        "ffmpeg", "-i", str(video_path),
        "-vf", "select='gt(scene,0.35)',showinfo",
        "-vsync", "vfr",
        "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    times = []
    for line in result.stderr.splitlines():
        if "pts_time:" in line:
            try:
                t = float(line.split("pts_time:")[1].split()[0])
                times.append(t)
            except (IndexError, ValueError):
                pass
    return times


def score_moments(energy: np.ndarray, times: np.ndarray,
                  scene_times: list, duration: float,
                  n_clips: int, clip_duration: float) -> list:
    """
    Score each time point and return the top `n_clips` non-overlapping moments.

    Scoring combines:
      - Smoothed RMS energy (excitement / loudness)
      - Energy contrast: how much louder this is vs. the preceding window (surprise)
      - Proximity bonus near scene cuts (visual action)
    """
    if len(energy) < 3:
        raise RuntimeError("Video too short to analyse.")

    # Smooth energy
    win = max(3, min(len(energy) // 10, 51))
    if win % 2 == 0:
        win += 1
    smooth = savgol_filter(energy, window_length=win, polyorder=2)
    smooth = np.clip(smooth, 0, None)

    # Contrast score: difference between current and 5-second-ago energy
    lag = max(1, int(5.0 / (times[1] - times[0]))) if len(times) > 1 else 1
    contrast = np.zeros_like(smooth)
    contrast[lag:] = np.clip(smooth[lag:] - smooth[:-lag], 0, None)

    # Normalize both signals to [0, 1]
    def norm(x):
        mn, mx = x.min(), x.max()
        return (x - mn) / (mx - mn + 1e-9)

    score = 0.6 * norm(smooth) + 0.4 * norm(contrast)

    # Boost score near scene cuts
    if scene_times:
        scene_arr = np.array(scene_times)
        for t in times:
            closest = np.min(np.abs(scene_arr - t))
            if closest < 2.0:
                idx = np.searchsorted(times, t)
                if idx < len(score):
                    score[idx] = min(1.0, score[idx] + 0.15)

    # Find peaks with minimum separation = clip_duration
    hop_sec = float(times[1] - times[0]) if len(times) > 1 else 0.25
    min_dist = max(1, int(clip_duration / hop_sec))
    peaks, _ = find_peaks(score, distance=min_dist, prominence=0.05)

    if len(peaks) == 0:
        # Fall back: evenly spaced
        step = max(1, len(score) // (n_clips + 1))
        peaks = np.array([step * (i + 1) for i in range(n_clips)])

    # Sort by score and take top n_clips
    peaks = sorted(peaks, key=lambda p: -score[p])[:n_clips]

    # Build moment dicts
    half = clip_duration / 2
    moments = []
    for p in sorted(peaks):  # sort by time for natural order
        center = float(times[p])
        start = max(0.0, center - half)
        end = min(duration, center + half)
        moments.append({
            "start": round(start, 2),
            "end": round(end, 2),
            "score": round(float(score[p]), 4),
        })

    return moments


# ---------------------------------------------------------------------------
# Clipping
# ---------------------------------------------------------------------------

def clip_moment(video_path: Path, moment: dict, index: int) -> str:
    """Clip a single moment from the video; return the filename."""
    CLIPS_DIR.mkdir(exist_ok=True)
    filename = f"clip_{uuid.uuid4().hex[:8]}_{index + 1}.mp4"
    out_path = CLIPS_DIR / filename

    cmd = [
        "ffmpeg",
        "-ss", str(moment["start"]),
        "-to", str(moment["end"]),
        "-i", str(video_path),
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        "-avoid_negative_ts", "make_zero",
        "-movflags", "+faststart",
        "-y",
        str(out_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg clipping failed:\n{result.stderr}")

    return filename


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def process_video(url: str, n_clips: int, clip_duration: float,
                  progress_cb=None) -> list:
    """
    Full pipeline: download → analyse → clip.
    Returns list of dicts: {filename, start, end, score, url}.
    """
    def cb(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    cb(5, "Downloading video…")
    video_path = download_video(url, progress_cb=None)

    cb(25, "Getting video duration…")
    duration = get_video_duration(video_path)

    cb(30, "Extracting audio…")
    audio = extract_audio_samples(video_path)

    cb(45, "Analysing audio energy…")
    energy, times = compute_energy(audio, sample_rate=16000)

    cb(55, "Detecting scene changes…")
    scene_times = detect_scene_changes(video_path)

    cb(65, "Scoring moments…")
    moments = score_moments(energy, times, scene_times,
                            duration, n_clips, clip_duration)

    clips = []
    for i, moment in enumerate(moments):
        pct = 70 + int(25 * (i + 1) / len(moments))
        cb(pct, f"Clipping moment {i + 1}/{len(moments)}…")
        filename = clip_moment(video_path, moment, i)
        clips.append({
            "filename": filename,
            "start": moment["start"],
            "end": moment["end"],
            "score": moment["score"],
            "url": f"/clips/{filename}",
        })

    cb(100, "done")
    return clips
