"""
Thin wrappers around ffmpeg / ffprobe (installed in the Docker image) for
audio and video ingestion: probing, splitting audio into speech-to-text
sized pieces, and grabbing still frames.
"""
import glob
import os
import re
import shutil
import subprocess

from .errors import IngestionError

_TIMEOUT_SECONDS = 1800


def ffmpeg_available():
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=_TIMEOUT_SECONDS, check=False)
    except FileNotFoundError as e:
        raise IngestionError("ffmpeg is not installed on the server, so audio/video files can't be processed.") from e
    except subprocess.TimeoutExpired as e:
        raise IngestionError("Timed out while converting this media file.") from e


def probe_duration(src):
    """Length in seconds (0.0 if unknown)."""
    result = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                   "-of", "default=noprint_wrappers=1:nokey=1", src])
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def has_stream(src, kind):
    """kind: 'a' (audio) or 'v' (video)."""
    result = _run(["ffprobe", "-v", "error", "-select_streams", kind,
                   "-show_entries", "stream=index", "-of", "csv=p=0", src])
    if result.returncode != 0:
        raise IngestionError(f"This file is not a readable media file: {result.stderr.strip()[-300:]}")
    return bool(result.stdout.strip())


def split_audio(src, out_dir, segment_seconds):
    """Re-encodes the audio track as small mono MP3 pieces of at most
    `segment_seconds` each - well under the transcription API's 25 MB limit
    whatever the source format or length. Returns the piece paths in order."""
    result = _run([
        "ffmpeg", "-nostdin", "-y", "-i", src, "-vn", "-ac", "1", "-ar", "16000",
        "-c:a", "libmp3lame", "-b:a", "48k",
        "-f", "segment", "-segment_time", str(int(segment_seconds)), "-reset_timestamps", "1",
        os.path.join(out_dir, "part_%04d.mp3"),
    ])
    if result.returncode != 0:
        raise IngestionError(f"Could not read the audio track: {result.stderr.strip()[-300:]}")
    return sorted(glob.glob(os.path.join(out_dir, "part_*.mp3")))


def is_silent(src, threshold_db=-50.0):
    """True if the loudest sample in `src` is below `threshold_db` -
    speech-to-text models tend to invent words for pure silence, so silent
    pieces are skipped rather than transcribed."""
    result = _run(["ffmpeg", "-nostdin", "-i", src, "-af", "volumedetect", "-vn", "-f", "null", "-"])
    match = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", result.stderr)
    if not match:
        return False
    return match.group(1) == "-inf" or float(match.group(1)) < threshold_db


def extract_frame(src, at_seconds, out_path):
    result = _run(["ffmpeg", "-nostdin", "-y", "-ss", f"{at_seconds:.2f}", "-i", src,
                   "-frames:v", "1", out_path])
    return result.returncode == 0 and os.path.exists(out_path)


def format_timestamp(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:d}:{secs:02d}"
