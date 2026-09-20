"""
analytics/dna_aura.py

Music DNA & Audio Aura Engine for PMIS 2.0.

Provides relatable, celebratory, and insightful music analytics:
- Dynamic Audio Aura (colors & evocative vibe title based on emotional pairing)
- The Secret Ingredient (common thread connecting songs)
- The Anomaly Track (the outlier song that breaks the pattern)
- The Maestro Monopoly (composer ownership percentage)
- The Zero Club (completely absent genres/moods)
- The Mood Trajectory (Focus Tunnel vs. Emotional Rollercoaster)
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from database.models import Track
import intelligence.ai_dj as ai_dj


@dataclass(frozen=True)
class AudioAuraResult:
    """Represents the computed Audio Aura and vibe personality."""

    primary_mood: str
    secondary_mood: str
    primary_color: str
    secondary_color: str
    gradient_css: str
    vibe_title: str
    vibe_summary: str
    avg_energy: int
    energy_label: str


@dataclass(frozen=True)
class SuperlativesResult:
    """Represents the playful quirks and DNA superlatives."""

    secret_ingredient: str
    anomaly_track: Track | None
    anomaly_reason: str
    maestro_name: str
    maestro_percentage: int
    maestro_explanation: str
    zero_club_items: list[str]
    trajectory_type: str  # "Locked-in Focus Tunnel" or "Emotional Rollercoaster"
    trajectory_explanation: str
    trajectory_variance: float


# Color & Title mapping for moods
MOOD_COLOR_MAP: dict[str, tuple[str, str]] = {
    "energetic": ("#F59E0B", "Neon Amber"),
    "workout": ("#EF4444", "Crimson Fire"),
    "dance": ("#10B981", "Electric Emerald"),
    "soulful": ("#8B5CF6", "Midnight Violet"),
    "sufi": ("#6366F1", "Mystic Indigo"),
    "romantic": ("#EC4899", "Sunset Rose"),
    "inspirational": ("#3B82F6", "Triumphant Blue"),
    "rock": ("#F97316", "Solar Orange"),
    "acoustic": ("#14B8A6", "Teal Breeze"),
    "lofi": ("#A855F7", "Lavender Dream"),
    "melancholic": ("#475569", "Storm Slate"),
    "celebratory": ("#FBBF24", "Golden Radiance"),
}

VIBE_TITLE_PAIRS: dict[tuple[str, str], str] = {
    ("energetic", "workout"): "High-Voltage Adrenaline & Power",
    ("workout", "inspirational"): "Relentless Defiance & Glory",
    ("soulful", "sufi"): "Late-Night Sufi Longing & Transcendence",
    ("romantic", "soulful"): "Poetic Yearning & Velvet Melodies",
    ("dance", "celebratory"): "Street Carnival & Pure Joy",
    ("energetic", "rock"): "Stadium Anthems & Electric Charge",
    ("soulful", "acoustic"): "Quiet Reflections & Starlit Solitude",
}


def compute_audio_aura(tracks: list[Track]) -> AudioAuraResult:
    """Compute the dynamic Audio Aura colors and evocative vibe title."""
    if not tracks:
        return AudioAuraResult(
            primary_mood="Eclectic",
            secondary_mood="Atmospheric",
            primary_color="#6366F1",
            secondary_color="#8B5CF6",
            gradient_css="radial-gradient(circle at 30% 30%, #6366F1 0%, #8B5CF6 50%, #0F172A 100%)",
            vibe_title="Eclectic Atmosphere",
            vibe_summary="A balanced collection with diverse musical textures.",
            avg_energy=50,
            energy_label="Balanced Rhythm",
        )

    # Collect all moods
    all_moods = [
        m.strip().lower()
        for t in tracks
        for m in (t.moods or [])
        if m and m.strip()
    ]

    mood_counts = Counter(all_moods)
    top_two = mood_counts.most_common(2)

    primary_mood = top_two[0][0].capitalize() if top_two else "Energetic"
    secondary_mood = top_two[1][0].capitalize() if len(top_two) > 1 else "Soulful"

    p_key = primary_mood.lower()
    s_key = secondary_mood.lower()

    col_primary = MOOD_COLOR_MAP.get(p_key, ("#F59E0B", "Amber"))[0]
    col_secondary = MOOD_COLOR_MAP.get(s_key, ("#8B5CF6", "Violet"))[0]

    # Generate custom title
    title_pair = (p_key, s_key)
    rev_pair = (s_key, p_key)
    if title_pair in VIBE_TITLE_PAIRS:
        vibe_title = VIBE_TITLE_PAIRS[title_pair]
    elif rev_pair in VIBE_TITLE_PAIRS:
        vibe_title = VIBE_TITLE_PAIRS[rev_pair]
    else:
        vibe_title = f"{primary_mood} Radiance & {secondary_mood} Depth"

    # Energy calculations
    energies = [ai_dj.calculate_track_energy(t) for t in tracks]
    avg_energy = int(round(sum(energies) / len(energies))) if energies else 50

    if avg_energy >= 80:
        energy_label = "High-Voltage Kinetic"
    elif avg_energy >= 60:
        energy_label = "Dynamic Groove"
    elif avg_energy >= 40:
        energy_label = "Mellow Horizon"
    else:
        energy_label = "Deep Ambient Solitude"

    vibe_summary = (
        f"Your listening frequency in this selection is {avg_energy}% {energy_label}, "
        f"blending {primary_mood} drive with undertones of {secondary_mood}."
    )

    gradient_css = (
        f"radial-gradient(circle at 20% 25%, {col_primary} 0%, transparent 55%), "
        f"radial-gradient(circle at 80% 75%, {col_secondary} 0%, #0F172A 70%)"
    )

    return AudioAuraResult(
        primary_mood=primary_mood,
        secondary_mood=secondary_mood,
        primary_color=col_primary,
        secondary_color=col_secondary,
        gradient_css=gradient_css,
        vibe_title=vibe_title,
        vibe_summary=vibe_summary,
        avg_energy=avg_energy,
        energy_label=energy_label,
    )


def detect_superlatives(tracks: list[Track]) -> SuperlativesResult:
    """Compute playful quirks, superlatives, anomalies, and the zero club."""
    if not tracks:
        return SuperlativesResult(
            secret_ingredient="No songs available to analyze.",
            anomaly_track=None,
            anomaly_reason="Library is empty.",
            maestro_name="None",
            maestro_percentage=0,
            maestro_explanation="No tracks found.",
            zero_club_items=[],
            trajectory_type="Locked-in Focus Tunnel",
            trajectory_explanation="Even flow throughout.",
            trajectory_variance=0.0,
        )

    # 1. The Secret Ingredient (Common Thread)
    # Check composers
    composers = [t.composer.strip() for t in tracks if t.composer and t.composer.strip()]
    comp_counts = Counter(composers)
    eras = [t.era_decade.strip() for t in tracks if t.era_decade and t.era_decade.strip()]
    era_counts = Counter(eras)

    if comp_counts:
        top_comp, comp_c = comp_counts.most_common(1)[0]
        comp_pct = int(round((comp_c / len(tracks)) * 100))
    else:
        top_comp, comp_pct = "Various Maestros", 0

    if era_counts:
        top_era, era_c = era_counts.most_common(1)[0]
        era_pct = int(round((era_c / len(tracks)) * 100))
    else:
        top_era, era_pct = "Multi-Decade", 0

    if comp_pct >= 40:
        secret_ingredient = f"Over {comp_pct}% of this soundscape is orchestrated by {top_comp}, defining its signature harmonic identity."
    elif era_pct >= 50:
        secret_ingredient = f"Deeply anchored in the {top_era} golden age ({era_pct}% of tracks), preserving authentic analog instrumentation."
    else:
        secret_ingredient = f"A fusion of {len(comp_counts)} distinct music directors united by acoustic rhythm and Indian cinematic melody."

    # 2. The Anomaly Track (Outlier Detection)
    energies = [ai_dj.calculate_track_energy(t) for t in tracks]
    avg_energy = sum(energies) / len(energies)

    # Find the track whose energy deviates the most from the mean
    max_diff = -1.0
    anomaly_track: Track | None = None
    anomaly_energy = 50

    for t, e in zip(tracks, energies):
        diff = abs(e - avg_energy)
        if diff > max_diff:
            max_diff = diff
            anomaly_track = t
            anomaly_energy = e

    if anomaly_track and len(tracks) > 2 and max_diff >= 20:
        if anomaly_energy < avg_energy:
            anomaly_reason = (
                f"While the rest averages {int(round(avg_energy))}% high-energy intensity, "
                f"this track drops to {anomaly_energy}% energy, acting as your secret emotional breather."
            )
        else:
            anomaly_reason = (
                f"While the surrounding tracks sit at a mellow {int(round(avg_energy))}%, "
                f"this track explodes to {anomaly_energy}% energy, breaking the pattern completely."
            )
    else:
        anomaly_track = tracks[0] if tracks else None
        anomaly_reason = "Remarkably harmonious! All tracks share an unusually consistent energy level."

    # 3. The Maestro Monopoly
    if comp_counts:
        maestro_name, m_count = comp_counts.most_common(1)[0]
        m_pct = int(round((m_count / len(tracks)) * 100))
        if m_pct >= 50:
            m_expl = f"If {maestro_name} took a sabbatical, this collection would lose {m_pct}% of its entire musical DNA."
        elif m_pct >= 30:
            m_expl = f"{maestro_name} holds a massive {m_pct}% creative share across this playlist."
        else:
            m_expl = f"Democratic sound design! Top composer ({maestro_name}) only holds {m_pct}%, leaving room for diverse voices."
    else:
        maestro_name = "Various"
        m_pct = 0
        m_expl = "No single composer dominates this collection."

    # 4. The Zero Club (What's completely absent)
    checklist = [
        ("Rap", ["rap", "hip-hop"]),
        ("Arijit Singh", ["arijit"]),
        ("Lofi", ["lofi"]),
        ("Heartbreak / Sad", ["sad", "heartbreak", "melancholic"]),
        ("EDM / Club", ["edm", "electronic", "club"]),
        ("Ghazal", ["ghazal"]),
    ]

    zero_items = []
    for label, keywords in checklist:
        found = False
        for t in tracks:
            t_text = f"{t.clean_title} {t.primary_artist or ''} {t.genre or ''} {' '.join(t.moods or [])} {' '.join(t.sub_genres or [])}".lower()
            if any(k in t_text for k in keywords):
                found = True
                break
        if not found:
            zero_items.append(label)

    # 5. Mood Trajectory (Variance analysis)
    if len(energies) > 1:
        variance = sum((e - avg_energy) ** 2 for e in energies) / len(energies)
        std_dev = math.sqrt(variance)
    else:
        variance = 0.0
        std_dev = 0.0

    if std_dev <= 14.0:
        trajectory_type = "Locked-in Focus Tunnel"
        trajectory_expl = (
            "Laser-focused consistency! Energy levels barely fluctuate (±"
            f"{int(round(std_dev))}%). Once you start playing, the vibe never drops."
        )
    else:
        trajectory_type = "The Emotional Rollercoaster"
        trajectory_expl = (
            f"Dynamic and thrilling! Energy swings widely (±{int(round(std_dev))}%) "
            "between explosive highs and soulful cooldowns."
        )

    return SuperlativesResult(
        secret_ingredient=secret_ingredient,
        anomaly_track=anomaly_track,
        anomaly_reason=anomaly_reason,
        maestro_name=maestro_name,
        maestro_percentage=m_pct,
        maestro_explanation=m_expl,
        zero_club_items=zero_items[:4],  # Top 4 missing items
        trajectory_type=trajectory_type,
        trajectory_explanation=trajectory_expl,
        trajectory_variance=round(std_dev, 1),
    )
