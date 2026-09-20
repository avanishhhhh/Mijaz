"""
tests/test_clean_youtube_metadata.py

Unit tests for clean_youtube_metadata() in pipeline/enricher.py.
Verifies conservative title and artist extraction:
- Legitimate artist names are preserved.
- Video/noise descriptors are not treated as artists.
- Pipe-separated clutter is cleaned.
- Unknown channels and known record labels do not become artists.
- Existing split_artists behavior continues to work seamlessly with extracted artists.
"""

import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from pipeline.enricher import clean_youtube_metadata, split_artists


def test_legitimate_artist_title_western_format():
    raw_title = "A.R. Rahman - Chale Chalo Best Video|Lagaan|Aamir Khan|Srinivas|Ashutosh Gowariker"
    title, artist = clean_youtube_metadata(raw_title, "SonyMusicIndiaVEVO")
    assert artist == "A.R. Rahman"
    assert title == "Chale Chalo"


def test_legitimate_artist_title_with_pipe_metadata():
    raw_title = "Vishal Dadlani - Brothers Anthem | Akshay Kumar, Sidharth Malhotra | Ajay-Atul"
    title, artist = clean_youtube_metadata(raw_title, "Sony Music India")
    assert artist == "Vishal Dadlani"
    assert title == "Brothers Anthem"


def test_video_descriptor_before_separator():
    raw_title = "Zinda Lyric Video - Bhaag Milkha Bhaag|Farhan Akhtar|Siddharth Mahadevan|Prasoon Joshi"
    title, artist = clean_youtube_metadata(raw_title, "Sony Music India")
    assert artist is None
    assert title == "Zinda"


def test_full_video_descriptor_before_separator():
    raw_title = "Lakshya Full Video - Title Track | Hrithik Roshan | Shankar Ehsaan Loy | Javed Akhtar"
    title, artist = clean_youtube_metadata(raw_title, "SonyMusicIndiaVEVO")
    assert artist is None
    assert title == "Lakshya"


def test_song_title_before_noise_descriptor():
    raw_title = "Chaiyya Chaiyya - Lyrical Video | Dil Se | Sukhwinder Singh | A R Rahman | Ishtar Music"
    title, artist = clean_youtube_metadata(raw_title, "Ishtar Music")
    assert artist is None
    assert title == "Chaiyya Chaiyya"


def test_ae_ajnabi_song_before_descriptor():
    raw_title = "Ae Ajnabi - Official Lyrical Video | Dil Se | Udit Narayan & Mahalaxmi  | A R Rahman"
    title, artist = clean_youtube_metadata(raw_title, "Ishtar Music")
    assert artist is None
    assert title == "Ae Ajnabi"


def test_multiple_artists_collaboration():
    raw_title = "Rahat Fateh Ali Khan & Momina Mustehsan - Afreen Afreen"
    title, artist = clean_youtube_metadata(raw_title, "Coke Studio")
    assert artist == "Rahat Fateh Ali Khan & Momina Mustehsan"
    assert title == "Afreen Afreen"

    split = split_artists(artist)
    assert split == ["Rahat Fateh Ali Khan", "Momina Mustehsan"]


def test_featured_artists_collaboration():
    raw_title = "Artist A feat. Artist B - Song Title"
    title, artist = clean_youtube_metadata(raw_title, "Some Channel")
    assert artist == "Artist A feat. Artist B"
    assert title == "Song Title"

    split = split_artists(artist)
    assert split == ["Artist A", "Artist B"]


def test_quoted_song_title():
    raw_title = 'Full Video: "Chak Lein De" | Chandni Chowk To China | Akshay Kumar, Deepika Padukone | Kailash Kher'
    title, artist = clean_youtube_metadata(raw_title, "T-Series")
    assert artist is None
    assert title == "Chak Lein De"


def test_normal_indian_and_international_artists():
    cases = [
        ("Arijit Singh - Tum Hi Ho", "T-Series", "Tum Hi Ho", "Arijit Singh"),
        ("Shreya Ghoshal - Teri Meri Prem Kahani", "T-Series", "Teri Meri Prem Kahani", "Shreya Ghoshal"),
        ("AP Dhillon - Brown Munde", "Run-Up Records", "Brown Munde", "AP Dhillon"),
        ("Karan Aujla - Softly", "Warner Music", "Softly", "Karan Aujla"),
        ("The Weeknd feat. Daft Punk - Starboy", "Republic", "Starboy", "The Weeknd feat. Daft Punk"),
    ]
    for raw_t, chan, expected_t, expected_a in cases:
        t, a = clean_youtube_metadata(raw_t, chan)
        assert t == expected_t, f"Failed for title in {raw_t!r}: got {t!r}, expected {expected_t!r}"
        assert a == expected_a, f"Failed for artist in {raw_t!r}: got {a!r}, expected {expected_a!r}"


def test_hyphenated_names_not_split():
    raw_title = "Chak De India Title Song | Shah Rukh Khan | Sukhvinder Singh | Salim-Sulaiman | Jaideep Sahni"
    title, artist = clean_youtube_metadata(raw_title, "YRF Music")
    assert artist is None
    assert title == "Chak De India"


def test_known_record_labels_never_become_artists():
    cases = [
        ("Jai Ho Slumdog Millionaire (Full Song)", "T-Series"),
        ("Ziddi Dil Full Video | MARY KOM | Feat Priyanka Chopra | Vishal Dadlani | HD", "Zee Music Company"),
        ("Sultan Title Song | Salman Khan, Anushka Sharma | Sukhwinder Singh", "YRF"),
        ("Urvashi Urvashi | Hum Se Hai Muqabala | Prabhu Deva | A.R.Rahman", "Ishtar Music"),
        ("Kisi Ki Muskurahaton Pe Ho Nisar | Raj Kapoor | Anari | Mukesh", "Shemaroo Filmi Gaane"),
    ]
    for raw_t, chan in cases:
        _, artist = clean_youtube_metadata(raw_t, chan)
        assert artist is None, f"Expected artist=None for channel {chan!r}, got {artist!r}"


def test_topic_channel_trusted_as_artist():
    raw_title = "Urvashi Urvashi"
    title, artist = clean_youtube_metadata(raw_title, "A.R. Rahman - Topic")
    assert artist == "A.R. Rahman"
    assert title == "Urvashi Urvashi"


def test_empty_or_whitespace_input():
    assert clean_youtube_metadata("") == ("", None)
    assert clean_youtube_metadata("   ") == ("", None)