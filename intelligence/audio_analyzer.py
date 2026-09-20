"""
intelligence/audio_analyzer.py

Audio Signal Extraction & Harmonic Intelligence Engine for PMIS 2.0.

Extracts physical audio signal attributes (BPM, Musical Key, Camelot Wheel Key,
LUFS Loudness, and Spectral Centroid/Brightness) using librosa and pyloudnorm.

Key Capabilities:
- Audio feature extraction from local or streamed audio arrays
- Krumhansl-Schmuckler key profile matching -> Camelot Wheel conversion (e.g. 8A, 5B)
- Loudness (LUFS) computation
- Harmonic compatibility checking between two Camelot keys
"""

from __future__ import annotations

import math
import os
import tempfile
import numpy as np
import librosa
import pyloudnorm as pysn

import database.repositories as repositories
from database.models import Track
from logger import get_logger

logger = get_logger(__name__)

# Camelot Wheel Mapping Dictionary
# Pitch classes: 0=C, 1=C#, 2=D, 3=D#, 4=E, 5=F, 6=F#, 7=G, 8=G#, 9=A, 10=A#, 11=B
_CAMELOT_MAP: dict[tuple[int, str], tuple[str, str]] = {
    (0, "major"): ("8B", "C Major"),
    (0, "minor"): ("5A", "C Minor"),
    (1, "major"): ("3B", "Db Major"),
    (1, "minor"): ("12A", "C# Minor"),
    (2, "major"): ("10B", "D Major"),
    (2, "minor"): ("7A", "D Minor"),
    (3, "major"): ("5B", "Eb Major"),
    (3, "minor"): ("2A", "Eb Minor"),
    (4, "major"): ("12B", "E Major"),
    (4, "minor"): ("9A", "E Minor"),
    (5, "major"): ("7B", "F Major"),
    (5, "minor"): ("4A", "F Minor"),
    (6, "major"): ("2B", "F# Major"),
    (6, "minor"): ("11A", "F# Minor"),
    (7, "major"): ("9B", "G Major"),
    (7, "minor"): ("6A", "G Minor"),
    (8, "major"): ("4B", "Ab Major"),
    (8, "minor"): ("1A", "Ab Minor"),
    (9, "major"): ("11B", "A Major"),
    (9, "minor"): ("8A", "A Minor"),
    (10, "major"): ("6B", "Bb Major"),
    (10, "minor"): ("3A", "Bb Minor"),
    (11, "major"): ("4B", "B Major"),
    (11, "minor"): ("10A", "B Minor"),
}

# Krumhansl-Schmuckler Key Profiles for Major and Minor scales
_MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def estimate_key_and_camelot(chroma_mean: np.ndarray) -> tuple[str, str]:
    """Estimate musical key name (e.g. 'A Minor') and Camelot key code (e.g. '8A').

    Arg:
        chroma_mean: 12-element numpy array representing average energy across 12 pitch classes.
    """
    best_corr = -float("inf")
    best_key_tuple = (9, "minor")  # Default fallback: A Minor

    for pitch_idx in range(12):
        # Shift profiles to match pitch_idx root
        shifted_major = np.roll(_MAJOR_PROFILE, pitch_idx)
        shifted_minor = np.roll(_MINOR_PROFILE, pitch_idx)

        # Pearson correlation coefficient
        corr_major = np.corrcoef(chroma_mean, shifted_major)[0, 1]
        corr_minor = np.corrcoef(chroma_mean, shifted_minor)[0, 1]

        if not np.isnan(corr_major) and corr_major > best_corr:
            best_corr = corr_major
            best_key_tuple = (pitch_idx, "major")

        if not np.isnan(corr_minor) and corr_minor > best_corr:
            best_corr = corr_minor
            best_key_tuple = (pitch_idx, "minor")

    camelot_code, key_name = _CAMELOT_MAP.get(best_key_tuple, ("8A", "A Minor"))
    return key_name, camelot_code


def analyze_audio_signal(y: np.ndarray, sr: int = 22050) -> dict[str, Any]:
    """Extract BPM, Key, Camelot Key, LUFS Loudness, and Spectral Centroid from audio array.

    Args:
        y: Audio time-series (NumPy float array)
        sr: Sampling rate (default 22050 Hz)

    Returns:
        dict with keys: bpm, musical_key, camelot_key, loudness_lufs, spectral_centroid
    """
    if len(y) == 0:
        return {}

    # 1. BPM / Tempo
    try:
        tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
        tempo_val = float(tempo[0]) if isinstance(tempo, (np.ndarray, list)) and len(tempo) > 0 else float(tempo)
        bpm = float(np.round(tempo_val, 1))
    except Exception as e:
        logger.warning(f"BPM calculation failed: {e}")
        bpm = 120.0


    # 2. Musical Key & Camelot Code
    try:
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
        chroma_mean = np.mean(chroma, axis=1)
        musical_key, camelot_key = estimate_key_and_camelot(chroma_mean)
    except Exception as e:
        logger.warning(f"Key detection failed: {e}")
        musical_key, camelot_key = "C Major", "8B"

    # 3. LUFS Loudness
    try:
        meter = pysn.Meter(sr)
        loudness_lufs = float(np.round(meter.integrated_loudness(y), 2))
        if math.isinf(loudness_lufs) or math.isnan(loudness_lufs):
            loudness_lufs = -14.0
    except Exception as e:
        logger.warning(f"Loudness calculation failed: {e}")
        loudness_lufs = -14.0

    # 4. Spectral Centroid (Timbre Brightness)
    try:
        sc = librosa.feature.spectral_centroid(y=y, sr=sr)
        spectral_centroid = float(np.round(float(np.mean(sc)), 1))
    except Exception as e:
        logger.warning(f"Spectral centroid calculation failed: {e}")
        spectral_centroid = 2200.0

    return {
        "bpm": bpm,
        "musical_key": musical_key,
        "camelot_key": camelot_key,
        "loudness_lufs": loudness_lufs,
        "spectral_centroid": spectral_centroid,
    }


def is_camelot_compatible(key1: str | None, key2: str | None) -> bool:
    """Check if two Camelot keys (e.g., '8A' and '8B' or '8A' and '9A') are harmonically compatible.

    Harmonic compatibility rules:
    - Same key (8A -> 8A)
    - Relative Major/Minor (8A <-> 8B)
    - Adjacent keys (+1 or -1 number, same letter) (8A <-> 7A or 9A)
    """
    if not key1 or not key2:
        return False

    if key1 == key2:
        return True

    try:
        num1, letter1 = int(key1[:-1]), key1[-1].upper()
        num2, letter2 = int(key2[:-1]), key2[-1].upper()

        # Relative major/minor (same number, different letter)
        if num1 == num2 and letter1 != letter2:
            return True

        # Neighboring key (same letter, number difference is 1 or 11/1 wrap)
        if letter1 == letter2:
            diff = abs(num1 - num2)
            if diff == 1 or diff == 11:
                return True
    except Exception:
        pass

    return False


def analyze_track_by_youtube_id(video_id: str, snippet_seconds: float = 30.0) -> dict[str, Any] | None:
    """Fetch audio snippet for a YouTube video ID via yt-dlp, extract features, and clean up.

    Temporary scratch file is deleted immediately. Zero long-term disk footprint.
    """
    if not video_id or not video_id.strip():
        return None

    temp_dir = tempfile.gettempdir()
    vid = video_id.strip()

    try:
        import yt_dlp
        import imageio_ffmpeg

        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

        ydl_opts = {
            "format": "bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "ffmpeg_location": ffmpeg_exe,
            "outtmpl": os.path.join(temp_dir, f"pmis_temp_{vid}.%(ext)s"),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "wav",
                }
            ],
            "postprocessor_args": [
                "-ss", "00:00:15", "-t", str(int(snippet_seconds))
            ],
        }
        url = f"https://www.youtube.com/watch?v={vid}"

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        temp_filename = None
        for f in os.listdir(temp_dir):
            if f.startswith(f"pmis_temp_{vid}"):
                temp_filename = os.path.join(temp_dir, f)
                break

        if not temp_filename or not os.path.exists(temp_filename):
            logger.warning(f"Temp audio file not created for video_id={vid}")
            return None

        # Load audio snippet using librosa
        y, sr = librosa.load(temp_filename, sr=22050, mono=True)
        results = analyze_audio_signal(y, sr=sr)
        return results
    except Exception as err:
        logger.warning(f"Failed audio snippet extraction for video_id={vid}: {err}")
        return None
    finally:
        # Cleanup temp file immediately
        try:
            for f in os.listdir(temp_dir):
                if f.startswith(f"pmis_temp_{vid}"):
                    os.remove(os.path.join(temp_dir, f))
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Asynchronous Background DSP Job Queue
# ---------------------------------------------------------------------------
import concurrent.futures
import threading
import uuid

_dsp_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="pmis_dsp_worker")
_job_registry_lock = threading.Lock()
_job_registry: dict[str, dict[str, Any]] = {}


def enqueue_audio_analysis(track_id: int, youtube_video_id: str) -> str:
    """Enqueue audio feature extraction in the background and return a job ticket ID."""
    job_id = str(uuid.uuid4())
    with _job_registry_lock:
        _job_registry[job_id] = {
            "job_id": job_id,
            "track_id": track_id,
            "youtube_video_id": youtube_video_id,
            "status": "queued",
            "enqueued_at": _utcnow().isoformat() if "_utcnow" in globals() else "",
            "completed_at": None,
            "result": None,
            "error": None,
        }

    def _dsp_task(jid: str, tid: int, vid: str):
        with _job_registry_lock:
            if jid in _job_registry:
                _job_registry[jid]["status"] = "processing"

        try:
            feats = analyze_track_by_youtube_id(vid)
            if feats:
                repositories.update_track_audio_features(
                    track_id=tid,
                    bpm=feats.get("bpm"),
                    musical_key=feats.get("musical_key"),
                    camelot_key=feats.get("camelot_key"),
                    loudness_lufs=feats.get("loudness_lufs"),
                    spectral_centroid=feats.get("spectral_centroid"),
                )
                with _job_registry_lock:
                    if jid in _job_registry:
                        _job_registry[jid]["status"] = "completed"
                        _job_registry[jid]["result"] = feats
            else:
                with _job_registry_lock:
                    if jid in _job_registry:
                        _job_registry[jid]["status"] = "failed"
                        _job_registry[jid]["error"] = "Audio feature extraction returned empty"
        except Exception as exc:
            logger.exception("Background audio DSP failed for track_id=%s, vid=%s: %s", tid, vid, exc)
            with _job_registry_lock:
                if jid in _job_registry:
                    _job_registry[jid]["status"] = "failed"
                    _job_registry[jid]["error"] = str(exc)

    _dsp_executor.submit(_dsp_task, job_id, track_id, youtube_video_id)
    return job_id


def get_audio_analysis_job_status(job_id: str) -> dict[str, Any] | None:
    """Return the status dictionary for an enqueued audio analysis job."""
    with _job_registry_lock:
        return _job_registry.get(job_id)




