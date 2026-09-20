"""
intelligence/audio_embedder.py

Audio Waveform Neural Embedding Engine for PMIS 2.0.

Extracts multi-dimensional Audio Sound Texture Vectors (128-dim) from 30-second audio snippets.
Captures vocal timbre, instrument harmonics (guitars, flutes, synths, drums),
spectral contrast, and tonal centroids via Librosa signal processing.
"""

from __future__ import annotations

import os
import tempfile
import numpy as np
import librosa

from logger import get_logger

logger = get_logger(__name__)


def extract_audio_texture_embedding(y: np.ndarray, sr: int) -> list[float]:
    """Extract a normalized 128-dimensional Audio Sound Texture Vector from an audio signal.

    Features:
        - 20 MFCCs (mean + std = 40 dims): Vocal timbre & formant texture
        - 7 Spectral Contrast bands (mean + std = 14 dims): Musical instrument clarity
        - 12 Chroma pitch classes (mean + std = 24 dims): Key & harmonic profile
        - 6 Tonnetz harmonic centroids (mean + std = 12 dims): Tonal harmony changes
        - Spectral Centroid, Rolloff, Bandwidth, ZCR (mean + std = 8 dims): Brightness & percussion
        - Zero-padding/Truncation to 128 dimensions, L2 normalized to unit length.
    """
    if y is None or len(y) == 0:
        return [0.0] * 128

    try:
        features: list[float] = []

        # 1. MFCCs (20 coefficients)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20)
        features.extend(np.mean(mfcc, axis=1).tolist())
        features.extend(np.std(mfcc, axis=1).tolist())

        # 2. Spectral Contrast (7 bands)
        stft = np.abs(librosa.stft(y))
        contrast = librosa.feature.spectral_contrast(S=stft, sr=sr)
        features.extend(np.mean(contrast, axis=1).tolist())
        features.extend(np.std(contrast, axis=1).tolist())

        # 3. Chroma Energy Distribution (12 pitch classes)
        chroma = librosa.feature.chroma_stft(S=stft, sr=sr)
        features.extend(np.mean(chroma, axis=1).tolist())
        features.extend(np.std(chroma, axis=1).tolist())

        # 4. Tonnetz (Tonal Pitch Centroids)
        harmonic = librosa.effects.harmonic(y)
        tonnetz = librosa.feature.tonnetz(y=harmonic, sr=sr)
        features.extend(np.mean(tonnetz, axis=1).tolist())
        features.extend(np.std(tonnetz, axis=1).tolist())

        # 5. Spectral Centroid, Rolloff, Bandwidth, ZCR
        cent = librosa.feature.spectral_centroid(y=y, sr=sr)
        rolloff = librosa.feature.spectral_rolloff(y=y, sr=sr)
        bw = librosa.feature.spectral_bandwidth(y=y, sr=sr)
        zcr = librosa.feature.zero_crossing_rate(y)

        for feat in [cent, rolloff, bw, zcr]:
            features.append(float(np.mean(feat)))
            features.append(float(np.std(feat)))

        # Ensure exact 128-dimensional vector
        vec = np.array(features[:128], dtype=np.float32)
        if len(vec) < 128:
            vec = np.pad(vec, (0, 128 - len(vec)), mode="constant")

        # L2 Unit Length Normalization for Cosine Similarity
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm

        return vec.tolist()

    except Exception as err:
        logger.warning("Audio texture embedding extraction failed: %s", err)
        return [0.0] * 128


def generate_track_audio_embedding_by_youtube_id(youtube_video_id: str) -> list[float] | None:
    """Download 30s audio snippet via yt-dlp to tempdir, compute 128-dim Audio Texture Vector, and cleanup."""
    if not youtube_video_id or not youtube_video_id.strip():
        return None

    url = f"https://www.youtube.com/watch?v={youtube_video_id.strip()}"
    temp_dir = tempfile.gettempdir()
    out_template = os.path.join(temp_dir, f"audio_emb_{youtube_video_id}.%(ext)s")
    final_wav = os.path.join(temp_dir, f"audio_emb_{youtube_video_id}.wav")

    import imageio_ffmpeg
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    try:
        import yt_dlp
        ydl_opts = {
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
                "preferredquality": "192",
            }],
            "outtmpl": out_template,
            "quiet": True,
            "no_warnings": True,
            "ffmpeg_location": ffmpeg_exe,
            "postprocessor_args": [
                "-ss", "00:00:30",
                "-t", "00:00:30"
            ],
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        if os.path.exists(final_wav):
            y, sr = librosa.load(final_wav, sr=22050, duration=30.0)
            return extract_audio_texture_embedding(y, sr)

    except Exception as exc:
        logger.warning("Audio embedding generation failed for video_id %s: %s", youtube_video_id, exc)
    finally:
        if os.path.exists(final_wav):
            try:
                os.remove(final_wav)
            except Exception:
                pass

    return None
