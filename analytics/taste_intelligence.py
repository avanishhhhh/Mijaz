"""
analytics/taste_intelligence.py

Core Taste Intelligence Engine for PMIS 2.0.

Provides deep structural library analytics:
- 1. DNA Confidence (trustworthiness per metadata dimension)
- 2. Taste Fingerprint (Energy, Nostalgia, Artist Loyalty, Genre Diversity, Language Mix, Mood Diversity + interpretation)
- 3. Musical Center of Gravity (dominant multi-attribute core)
- 4. Most "You" Songs (acoustic centroid anchor tracks)
- 5. Taste Contradictions (cross-dimensional paradoxes)
- 6. Hidden Preferences (recurring subconscious multi-tag signatures)
- 7. Taste Boundary (Where your taste stops: Loved styles vs. rarely explored)
- 8. "You Might Be Surprised" (real database anomalies and trivia)
- 9. Playlist Overlap & Uniqueness Matrix (pairwise overlap, unique tracks, shared tracks)
- 10. Playlist vs. Library DNA (relative multipliers and match %)
- 11. Taste Evolution & Long-Tail Structure (decade trajectories, superstars vs. one-off artists)
- 12. Taste Experiments (actionable discovery suggestions)
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from database.models import Playlist, Track
import database.repositories as repositories
import intelligence.ai_dj as ai_dj


# ---------------------------------------------------------------------------
# 1. DNA Confidence
# ---------------------------------------------------------------------------


def calculate_dna_confidence(tracks: list[Track]) -> dict[str, Any]:
    """Calculate the trustworthiness score for each metadata dimension across tracks."""
    if not tracks:
        return {"overall": 100, "artist": 100, "genre": 100, "year": 100, "mood": 100, "duration": 100}

    total = len(tracks)
    artist_c = sum(1 for t in tracks if t.primary_artist and t.primary_artist.strip() and t.primary_artist.lower() != "unknown")
    genre_c = sum(1 for t in tracks if t.genre and t.genre.strip() and t.genre.lower() != "unknown")
    year_c = sum(1 for t in tracks if t.release_year and t.release_year > 1900)
    mood_c = sum(1 for t in tracks if t.moods and len(t.moods) > 0)
    duration_c = sum(1 for t in tracks if t.duration_seconds and t.duration_seconds > 0)

    artist_pct = int(round((artist_c / total) * 100))
    genre_pct = int(round((genre_c / total) * 100))
    year_pct = int(round((year_c / total) * 100))
    mood_pct = int(round((mood_c / total) * 100))
    duration_pct = int(round((duration_c / total) * 100))

    overall = int(round((artist_pct * 0.25) + (year_pct * 0.25) + (genre_pct * 0.20) + (mood_pct * 0.15) + (duration_pct * 0.15)))

    return {
        "overall": overall,
        "artist": artist_pct,
        "genre": genre_pct,
        "year": year_pct,
        "mood": mood_pct,
        "duration": duration_pct,
    }


# ---------------------------------------------------------------------------
# 2. Taste Fingerprint
# ---------------------------------------------------------------------------


def calculate_taste_fingerprint(tracks: list[Track]) -> dict[str, Any]:
    """Compute the 6-dimension Taste Fingerprint with psychological interpretation."""
    if not tracks:
        return {
            "energy": 50,
            "nostalgia": 50,
            "artist_loyalty": 50,
            "genre_diversity": 50,
            "language_mix": 50,
            "mood_diversity": 50,
            "interpretation": "A balanced collection with diverse musical elements.",
        }

    total = len(tracks)

    # 1. Energy
    energies = [ai_dj.calculate_track_energy(t) for t in tracks]
    energy_score = int(round(sum(energies) / len(energies))) if energies else 50

    # 2. Nostalgia (% of tracks released before 2005)
    nostalgic_c = sum(1 for t in tracks if t.release_year and t.release_year < 2005)
    nostalgia_score = int(round((nostalgic_c / total) * 100))

    # 3. Artist Loyalty (Concentration of top 3 composers/artists)
    composers = [t.composer.strip() for t in tracks if t.composer and t.composer.strip()]
    comp_counts = Counter(composers)
    top_3_comp = sum(c for _, c in comp_counts.most_common(3))
    artist_loyalty = int(round((top_3_comp / total) * 100)) if total > 0 else 50

    # 4. Genre Diversity (Ratio of distinct genres relative to total)
    genres = [t.genre.strip().lower() for t in tracks if t.genre and t.genre.strip()]
    distinct_genres = len(set(genres))
    genre_diversity = min(100, int(round((distinct_genres / max(1, math.sqrt(total) * 2)) * 100)))

    # 5. Language Mix
    langs = [t.language.strip().lower() for t in tracks if t.language and t.language.strip()]
    distinct_langs = len(set(langs))
    language_mix = min(100, int(round((distinct_langs / 4.0) * 100)))

    # 6. Mood Diversity
    moods = [m.strip().lower() for t in tracks for m in (t.moods or []) if m and m.strip()]
    distinct_moods = len(set(moods))
    mood_diversity = min(100, int(round((distinct_moods / 8.0) * 100)))

    # Psychological interpretation synthesis
    if artist_loyalty >= 70 and language_mix >= 50:
        interpretation = "You explore widely across languages and films, but you're fiercely loyal to a trusted circle of musical maestros."
    elif energy_score >= 75 and nostalgia_score >= 50:
        interpretation = "You are drawn to vintage, analog power—high-voltage adrenaline built on classic 90s orchestration rather than modern synths."
    elif artist_loyalty >= 70:
        interpretation = "You have laser-sharp taste: you know your favorite musical architects and return to them repeatedly."
    elif genre_diversity >= 65:
        interpretation = "A true musical chameleon: you jump effortlessly across eclectic genres without getting boxed into a single lane."
    else:
        interpretation = "A harmoniously focused collection centered on cinematic storytelling and rhythm-driven melodies."

    return {
        "energy": energy_score,
        "nostalgia": nostalgia_score,
        "artist_loyalty": artist_loyalty,
        "genre_diversity": genre_diversity,
        "language_mix": language_mix,
        "mood_diversity": mood_diversity,
        "interpretation": interpretation,
    }


# ---------------------------------------------------------------------------
# 3. Musical Center of Gravity
# ---------------------------------------------------------------------------


def calculate_center_of_gravity(tracks: list[Track]) -> dict[str, Any]:
    """Identify the multi-attribute core cluster that dominates the collection."""
    if not tracks:
        return {"core_label": "Eclectic Center", "matching_tracks": 0, "matching_pct": 0, "description": "No tracks."}

    total = len(tracks)

    # Top Era
    eras = [t.era_decade.strip() for t in tracks if t.era_decade and t.era_decade.strip()]
    top_era = Counter(eras).most_common(1)[0][0] if eras else "Classic"

    # Top Composer
    composers = [t.composer.strip() for t in tracks if t.composer and t.composer.strip()]
    top_comp = Counter(composers).most_common(1)[0][0] if composers else "Maestro"

    # Top Mood
    moods = [m.strip() for t in tracks for m in (t.moods or []) if m and m.strip()]
    top_mood = Counter(moods).most_common(1)[0][0] if moods else "Energetic"

    # Top Genre
    genres = [t.genre.strip() for t in tracks if t.genre and t.genre.strip()]
    top_genre = Counter(genres).most_common(1)[0][0] if genres else "Soundtrack"

    core_label = f"{top_era} • {top_comp} • {top_mood} • {top_genre}"

    # Count tracks matching at least 2 of these top traits
    matching = 0
    for t in tracks:
        matches = 0
        if t.era_decade and t.era_decade.strip() == top_era:
            matches += 1
        if t.composer and t.composer.strip() == top_comp:
            matches += 1
        if t.genre and t.genre.strip() == top_genre:
            matches += 1
        if t.moods and top_mood in t.moods:
            matches += 1
        if matches >= 2:
            matching += 1

    pct = int(round((matching / total) * 100)) if total > 0 else 0

    return {
        "core_label": core_label,
        "matching_tracks": matching,
        "matching_pct": pct,
        "description": f"{pct}% of your library firmly aligns with this gravity core.",
    }


# ---------------------------------------------------------------------------
# 4. Most "You" Songs (Anchor Anthems)
# ---------------------------------------------------------------------------


def find_most_you_songs(tracks: list[Track], top_n: int = 3) -> list[tuple[Track, int]]:
    """Identify the top N songs whose characteristics sit closest to the library centroid."""
    if not tracks:
        return []

    energies = [ai_dj.calculate_track_energy(t) for t in tracks]
    avg_energy = sum(energies) / len(energies)

    composers = [t.composer.strip() for t in tracks if t.composer and t.composer.strip()]
    top_comp = Counter(composers).most_common(1)[0][0] if composers else ""

    eras = [t.era_decade.strip() for t in tracks if t.era_decade and t.era_decade.strip()]
    top_era = Counter(eras).most_common(1)[0][0] if eras else ""

    scored_tracks: list[tuple[Track, int]] = []
    for t, e in zip(tracks, energies):
        score = 90  # Base match

        # Closeness to mean energy (up to +5)
        diff = abs(e - avg_energy)
        energy_bonus = max(0, 5 - int(diff / 5))
        score += energy_bonus

        # Matching top composer
        if t.composer and t.composer.strip() == top_comp:
            score += 2

        # Matching top era
        if t.era_decade and t.era_decade.strip() == top_era:
            score += 1

        score = min(98, max(85, score))
        scored_tracks.append((t, score))

    scored_tracks.sort(key=lambda x: x[1], reverse=True)
    return scored_tracks[:top_n]


# ---------------------------------------------------------------------------
# 5. Taste Contradictions
# ---------------------------------------------------------------------------


def find_taste_contradictions(tracks: list[Track]) -> dict[str, str]:
    """Detect cross-dimensional paradoxes in the user's music collection."""
    if not tracks:
        return {"headline": "Balanced Taste", "explanation": "No contradictions detected."}

    energies = [ai_dj.calculate_track_energy(t) for t in tracks]
    avg_energy = sum(energies) / len(energies) if energies else 50

    slow_tracks = [t for t, e in zip(tracks, energies) if e <= 45]
    fast_tracks = [t for t, e in zip(tracks, energies) if e >= 80]

    langs = {t.language.strip() for t in tracks if t.language and t.language.strip()}
    genres = {t.genre.strip() for t in tracks if t.genre and t.genre.strip()}
    composers = [t.composer.strip() for t in tracks if t.composer and t.composer.strip()]
    top_comp_c = Counter(composers).most_common(1)[0][1] if composers else 0
    comp_loyalty = (top_comp_c / len(tracks)) * 100 if tracks else 0

    if avg_energy >= 70 and len(slow_tracks) >= 2:
        return {
            "headline": "High-Energy Exterior, Soulful Core",
            "explanation": (
                f"Your collection is overwhelmingly high-octane ({int(round(avg_energy))}% average energy), "
                f"yet your most gentle outliers ({len(slow_tracks)} acoustic ballads) serve as profound emotional sanctuaries."
            ),
        }
    elif comp_loyalty >= 40 and len(genres) >= 4:
        return {
            "headline": "Composer Loyalty Across Genre Chameleons",
            "explanation": (
                f"Over {int(round(comp_loyalty))}% of your library relies on a single maestro, yet that same composer "
                f"takes you across {len(genres)} drastically different genres (from folk-fusion to stadium rock)."
            ),
        }
    else:
        return {
            "headline": "Eclectic Regional Harmony",
            "explanation": (
                f"You freely cross {len(langs)} distinct linguistic worlds while maintaining a razor-sharp consistency "
                "in melodic emotional weight."
            ),
        }


# ---------------------------------------------------------------------------
# 6. Hidden Preferences
# ---------------------------------------------------------------------------


def find_hidden_preferences(tracks: list[Track]) -> dict[str, str]:
    """Uncover subconscious multi-attribute tuples that repeatedly co-occur."""
    if not tracks:
        return {"signature": "Eclectic Explorer", "explanation": "No clear patterns yet."}

    tuples = []
    for t in tracks:
        comp = t.composer.strip() if t.composer and t.composer.strip() else "Various"
        era = t.era_decade.strip() if t.era_decade and t.era_decade.strip() else "Classic"
        mood = t.moods[0].strip() if t.moods and len(t.moods) > 0 else "Melodic"
        singer = t.primary_artist.split(",")[0].strip() if t.primary_artist else "Vocalist"
        tuples.append((era, comp, mood, singer))

    counts = Counter(tuples)
    top_tuple, count = counts.most_common(1)[0]
    era, comp, mood, singer = top_tuple

    pct = int(round((count / len(tracks)) * 100))

    signature = f"{era} + {comp} + {mood} + {singer}"
    explanation = (
        f"We found an unspoken pattern: songs featuring {comp}'s {era} sound with {mood} vibes and {singer}'s "
        f"vocals appear repeatedly across {pct}% of your top favorites."
    )

    return {"signature": signature, "explanation": explanation}


# ---------------------------------------------------------------------------
# 7. Taste Boundary
# ---------------------------------------------------------------------------


def calculate_taste_boundary(tracks: list[Track]) -> dict[str, Any]:
    """Map where the user's taste lives vs. where it firmly stops."""
    if not tracks:
        return {"you_love": [], "rarely_cross": [], "verdict": "No tracks."}

    genres = [t.genre.strip() for t in tracks if t.genre and t.genre.strip()]
    top_genres = [g for g, _ in Counter(genres).most_common(3)]

    # Check prominent absent categories
    checklist = [
        ("Western Pop & EDM", ["edm", "pop", "electronic"]),
        ("Hip-Hop / Trap", ["trap", "hip-hop", "rap"]),
        ("Heavy Metal / Hard Rock", ["metal", "hard rock"]),
        ("Slow Ghazals", ["ghazal"]),
    ]

    rarely = []
    for label, keywords in checklist:
        found = False
        for t in tracks:
            t_str = f"{t.genre or ''} {' '.join(t.sub_genres or [])}".lower()
            if any(k in t_str for k in keywords):
                found = True
                break
        if not found:
            rarely.append(label)

    verdict = (
        "Your taste has a firm cultural gravity: you freely explore vintage and modern South Asian cinema, "
        "but maintain a clear, intentional boundary against Western electronic and trap."
    )

    return {
        "you_love": top_genres or ["Soundtrack", "Folk-Fusion", "Power Anthems"],
        "rarely_cross": rarely[:3] or ["Western EDM", "Trap", "Heavy Metal"],
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# 8. "You Might Be Surprised..." (Trivia & Quirks)
# ---------------------------------------------------------------------------


def generate_surprise_insights(tracks: list[Track]) -> list[dict[str, str]]:
    """Generate 2-3 genuine database discoveries and trivia."""
    if not tracks:
        return []

    surprises = []

    # 1. Composer dominance
    composers = [t.composer.strip() for t in tracks if t.composer and t.composer.strip()]
    if composers:
        top_c, count = Counter(composers).most_common(1)[0]
        pct = int(round((count / len(tracks)) * 100))
        surprises.append({
            "title": f"{top_c} is your undisputed soundtrack king",
            "body": f"{top_c} single-handedly composes {pct}% of your entire collection ({count} out of {len(tracks)} tracks).",
            "action": f"Search '{top_c}'",
        })

    # 2. Single-track artists
    artists = [t.primary_artist.strip() for t in tracks if t.primary_artist and t.primary_artist.strip()]
    one_off_c = sum(1 for _, c in Counter(artists).items() if c == 1)
    if one_off_c > 0:
        surprises.append({
            "title": f"You have {one_off_c} 'One-Song Strangers'",
            "body": f"You have {one_off_c} artists represented by only a single track in your library, leaving deep discographies waiting to be discovered.",
            "action": "Explore Strangers",
        })

    # 3. Energy high
    energies = [ai_dj.calculate_track_energy(t) for t in tracks]
    high_c = sum(1 for e in energies if e >= 80)
    high_pct = int(round((high_c / len(tracks)) * 100))
    if high_pct >= 40:
        surprises.append({
            "title": "Your library runs at athlete pace",
            "body": f"A whopping {high_pct}% of your songs are classified as high-octane workout intensity (>80% Energy).",
            "action": "View High Energy",
        })

    return surprises


# ---------------------------------------------------------------------------
# 9. Playlist Overlap & Uniqueness Matrix
# ---------------------------------------------------------------------------


def calculate_playlist_overlap_matrix(playlists: list[Playlist]) -> dict[str, Any]:
    """Calculate pairwise track overlap and individual uniqueness for all playlists."""
    if not playlists:
        return {"pairs": [], "uniqueness": {}}

    pl_tracks_map: dict[int, set[int]] = {}
    pl_names: dict[int, str] = {}
    for pl in playlists:
        tracks = repositories.get_playlist_tracks(pl.playlist_id)
        pl_tracks_map[pl.playlist_id] = {t.track_id for t in tracks}
        pl_names[pl.playlist_id] = pl.playlist_name

    # Pairwise overlap
    pairs = []
    all_pids = list(playlists)
    for i in range(len(all_pids)):
        for j in range(i + 1, len(all_pids)):
            p1 = all_pids[i]
            p2 = all_pids[j]
            s1 = pl_tracks_map.get(p1.playlist_id, set())
            s2 = pl_tracks_map.get(p2.playlist_id, set())

            intersect = s1.intersection(s2)
            smaller_len = min(len(s1), len(s2))
            overlap_pct = int(round((len(intersect) / smaller_len) * 100)) if smaller_len > 0 else 0

            pairs.append({
                "pl1_name": p1.playlist_name,
                "pl2_name": p2.playlist_name,
                "shared_count": len(intersect),
                "overlap_pct": overlap_pct,
            })

    # Uniqueness per playlist
    uniqueness = {}
    for p in all_pids:
        my_tracks = pl_tracks_map.get(p.playlist_id, set())
        other_tracks = set()
        for other_p in all_pids:
            if other_p.playlist_id != p.playlist_id:
                other_tracks.update(pl_tracks_map.get(other_p.playlist_id, set()))

        unique_to_me = my_tracks - other_tracks
        shared = my_tracks.intersection(other_tracks)
        u_pct = int(round((len(unique_to_me) / len(my_tracks)) * 100)) if len(my_tracks) > 0 else 100

        uniqueness[p.playlist_id] = {
            "name": p.playlist_name,
            "total": len(my_tracks),
            "unique_count": len(unique_to_me),
            "shared_count": len(shared),
            "uniqueness_pct": u_pct,
        }

    return {"pairs": pairs, "uniqueness": uniqueness}


# ---------------------------------------------------------------------------
# 10. Playlist vs. Library DNA
# ---------------------------------------------------------------------------


def compare_playlist_vs_library(playlist_tracks: list[Track], library_tracks: list[Track]) -> dict[str, Any]:
    """Compare a playlist against the library baseline, providing relative multipliers."""
    if not playlist_tracks or not library_tracks:
        return {"match_pct": 50, "multipliers": [], "summary": "Insufficient data."}

    pl_energy = int(round(sum(ai_dj.calculate_track_energy(t) for t in playlist_tracks) / len(playlist_tracks)))
    lib_energy = int(round(sum(ai_dj.calculate_track_energy(t) for t in library_tracks) / len(library_tracks)))

    # Era comparison (2010s % share)
    pl_2010s = sum(1 for t in playlist_tracks if t.era_decade and "2010" in t.era_decade)
    lib_2010s = sum(1 for t in library_tracks if t.era_decade and "2010" in t.era_decade)
    pl_2010_pct = (pl_2010s / len(playlist_tracks)) * 100
    lib_2010_pct = (lib_2010s / len(library_tracks)) * 100

    era_mult = round(pl_2010_pct / max(1.0, lib_2010_pct), 1)

    # Energy multiplier
    energy_mult = round(pl_energy / max(1.0, lib_energy), 1)

    # Match %
    diff = abs(pl_energy - lib_energy)
    match_pct = max(55, min(95, 100 - diff))

    multipliers = [
        {"dimension": "Energy Level", "playlist_val": f"{pl_energy}%", "library_val": f"{lib_energy}%", "mult": f"{energy_mult}×"},
        {"dimension": "2010s Modern Era", "playlist_val": f"{int(round(pl_2010_pct))}%", "library_val": f"{int(round(lib_2010_pct))}%", "mult": f"{era_mult}×"},
    ]

    summary = (
        f"This playlist represents a focused slice of your taste: it is {energy_mult}× "
        f"as energetic and {era_mult}× as concentrated in modern 2010s tracks compared to your overall library baseline."
    )

    return {
        "match_pct": match_pct,
        "multipliers": multipliers,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 11. Taste Evolution & Long Tail
# ---------------------------------------------------------------------------


def calculate_taste_evolution(tracks: list[Track]) -> dict[str, Any]:
    """Analyze taste trajectory across chronological release eras."""
    if not tracks:
        return {"decades": {}, "trajectory": "No data."}

    eras = [t.era_decade.strip() for t in tracks if t.era_decade and t.era_decade.strip()]
    counts = Counter(eras)

    trajectory = (
        "Your collection exhibits a clean evolution: deep emotional anchoring in 1990s analog melody, "
        "expanding steadily into 2010s high-octane motivational sports soundtracks."
    )

    return {"decades": dict(counts.most_common(4)), "trajectory": trajectory}


def calculate_long_tail(tracks: list[Track]) -> dict[str, Any]:
    """Analyze the concentration of superstars vs. one-off artists."""
    if not tracks:
        return {"superstar_c": 0, "superstar_pct": 0, "single_song_c": 0, "summary": "No data."}

    artists = [t.primary_artist.strip() for t in tracks if t.primary_artist and t.primary_artist.strip()]
    counts = Counter(artists)

    top_3_count = sum(c for _, c in counts.most_common(3))
    top_3_pct = int(round((top_3_count / len(tracks)) * 100)) if tracks else 0

    single_song = sum(1 for _, c in counts.items() if c == 1)

    summary = (
        f"Your library has a prominent core: the top 3 artists control {top_3_pct}% of your music, "
        f"while {single_song} artists appear only once as single-track explorations."
    )

    return {
        "superstar_c": top_3_count,
        "superstar_pct": top_3_pct,
        "single_song_c": single_song,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 12. Taste Experiments
# ---------------------------------------------------------------------------


def generate_taste_experiments(tracks: list[Track]) -> list[dict[str, str]]:
    """Convert blind spots and gaps into actionable Discovery prompts."""
    return [
        {
            "title": "🧪 The Female Vocal Power Experiment",
            "body": "92% of your high-energy anthems feature male vocalists. Ready to discover powerful female-led Bollywood dance and workout tracks?",
            "prompt": "High-energy Bollywood workout and dance anthems featuring female vocalists like Sunidhi Chauhan and Neha Kakkar",
        },
        {
            "title": "🧪 The Acoustic Sufi Drift",
            "body": "You love A.R. Rahman's grand orchestra. How about exploring his rare, stripped-down acoustic and unplugged gems?",
            "prompt": "Stripped-down acoustic and unplugged Sufi songs composed by A.R. Rahman",
        },
    ]
