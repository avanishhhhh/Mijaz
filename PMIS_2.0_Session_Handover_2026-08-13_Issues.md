# PMIS 2.0 — Session Handover / Current Product State

**Date:** 13 August 2026  
**Project:** Personal Music Intelligence System (PMIS 2.0)

---

## 1. What PMIS is

PMIS is being developed as an intelligent personal music system built around the user's own music library.

Core product philosophy:

> **Discover → Understand → Create → Manage → Enjoy**

The product should help the user do things with their music, not simply display database statistics.

The UI/UX blueprint's guiding principle is:

> Every screen should help the user discover, understand, create, manage, or enjoy music.

The current UI blueprint is the product-level baseline. It defines the intended global shell, Home, Discover, Library, Playlist Detail, Playlist Studio, Smart Queue, Ask PMIS, Music DNA, YouTube Import/Sync, and related journeys.

---

# 2. Current implementation foundation

The backend already contains substantial capabilities:

- YouTube playlist/track ingestion
- Track metadata enrichment
- Deduplication
- Persistence/database layer
- Playlist relationships
- Query parsing
- Retrieval
- Ranking
- Recommendations
- Smart Queue
- Music DNA
- Library analytics
- YouTube integration/sync
- Playlist management foundations

Important uploaded modules include:

- `config.py`
- `logger.py`
- `schema.py`
- `models.py`
- `database.py`
- `repositories.py`
- `openai_client.py`
- `youtube_client.py`
- `fetcher.py`
- `enricher.py`
- `indexer.py`
- `orchestrator.py`
- `deduplicator.py`
- `query_parser.py`
- `retrieval.py`
- `ranking.py`
- `recommender.py`
- `smart_queue.py`
- `music_dna.py`
- `library_analytics.py`

The architecture already separates ingestion, enrichment, retrieval, ranking, recommendation, queueing and analytics reasonably well.

---

# 3. Major issues explicitly identified by Avanish

These are the issues the user has personally identified during this session. They are the priority problem list.

## Issue 1 — Recommendation quality is poor

Current recommendations are not good enough.

This is a major product problem because recommendation quality is central to PMIS.

Future improvement should focus on better constraint handling, metadata quality, artist normalization, diversity, personalization and better recommendation logic.

Do NOT treat this simply as a UI problem.

---

## Issue 2 — Metadata completeness is poor

A large portion of imported songs has missing metadata.

Examples visible in the current library:

- Genre missing
- Release year missing
- Language missing
- Some values appear as `null`
- Some tracks have partial metadata while others have much more complete metadata

This weakens:

- Search
- Filtering
- Recommendations
- Music DNA
- Analytics
- Playlist intelligence

---

## Issue 3 — Multiple artists are stored as one artist string

Examples:

`Rahat Fateh Ali Khan & Momina Mustehsan`

and other compound values such as:

`Sukhwinder Singh, Shreya Ghoshal`

are currently treated as one artist value.

This causes:

- Incorrect artist library
- Incorrect artist counts
- Weak artist search
- Weak artist recommendations
- Incorrect Music DNA
- Incorrect analytics
- Difficulty finding songs by an individual artist

### Required direction

Artists should be represented as separate artist entities/values internally.

Example:

Track
- Artist 1 → Rahat Fateh Ali Khan
- Artist 2 → Momina Mustehsan

The UI can still display:

`Rahat Fateh Ali Khan, Momina Mustehsan`

but the database/retrieval/analytics layers must understand them as separate artists.

---

# 4. Metadata Resolution — agreed solution direction

A major solution discussed and saved to memory is to stop treating YouTube as the authoritative metadata source.

## Current model

YouTube
→ LLM metadata enrichment
→ PMIS

## Proposed model

YouTube
→ identify/import song
→ song matching
→ external music metadata sources
→ cross-verification
→ canonical PMIS metadata
→ LLM only for unresolved fields

Potential external sources discussed:

- MusicBrainz as a primary structured music metadata source
- Discogs as a secondary verification/source
- Other suitable sources where appropriate
- Spotify may be supplementary, but should not be treated as the foundation

### Important principle

Do not blindly overwrite conflicting metadata.

Instead:

- Match the song
- Compare sources
- Assign confidence
- Record provenance/source for each field
- Auto-update high-confidence matches
- Flag ambiguous matches for secondary verification

### Stable identifiers

Use identifiers such as ISRC where available to improve song matching.

### Metadata provenance

Ideally each important field should know its source, for example:

- MusicBrainz
- Discogs
- YouTube
- LLM

and ideally a confidence score.

### Core architecture

YouTube raw data
→ Song Matching Engine
→ MusicBrainz / Discogs / other sources
→ Metadata Resolver
→ Confidence Validation
→ LLM for unresolved fields
→ Canonical PMIS Track

This should improve:

- Metadata completeness
- Artist normalization
- Recommendation quality
- Search
- Analytics
- Music DNA

Do not implement this yet until the full issue list is complete.

---

# 5. Issue 4 — Playback behavior is unclear

Current Playlist Detail has a `Play` button.

When clicked, the UI displays a message such as:

`Playing "Z--Punjabi"...`

but the user does not know where the song is actually playing.

There is no clear PMIS player and no obvious YouTube handoff.

## Decision — LOCKED

PMIS should NOT build its own music player.

When the user clicks Play:

> **Play → YouTube**

The corresponding YouTube song/video should open/play on YouTube.

### Therefore PMIS does NOT need to build:

- Audio player
- Progress bar
- Volume controls
- Play/pause engine
- Streaming infrastructure
- Full music-player section

The UI should make the destination explicit.

Prefer:

`▶ Play on YouTube`

instead of an ambiguous:

`▶ Play`

PMIS is the intelligence/library/playlist-management layer.

YouTube remains the playback layer.

---

# 6. Issue 5 — No Delete Playlist option

Playlist Detail currently provides actions such as:

- Play
- Queue
- Edit in Playlist Studio
- Export to YouTube

but no obvious Delete Playlist option.

## Required behavior

Provide a contextual `⋮` menu or equivalent.

Example:

- Edit
- Duplicate
- Sync
- Export to YouTube
- Delete

### Important safety distinction

Deleting a playlist from PMIS must NOT automatically mean deleting the original YouTube playlist.

Recommended wording:

> **Delete from PMIS**

Confirmation should clearly say:

> This will remove the playlist from your PMIS library. Your original YouTube playlist will not be deleted.

If true YouTube deletion is ever supported, it should be a separate explicit action with its own confirmation.

---

# 7. Issue 6 — Playlist Detail repeats basic information

Current Playlist Detail header already shows:

`214 songs • 19h 22m • Source: YouTube`

Then Playlist Overview repeats:

- Track Count → 214 tracks
- Total Duration → 19h 22m

This is redundant.

## Required direction

Keep the compact summary in the Playlist header.

Do NOT repeat the same Track Count and Total Duration immediately below.

---

# 8. Issue 7 — Do NOT put playlist analytics on normal Playlist Detail

This decision was explicitly clarified by the user.

The normal Playlist Detail screen should NOT become an analytics dashboard.

Do not prominently show:

- Track-count analytics
- Duration analytics
- Artist distributions
- Genre distributions
- Language distributions
- Mood distributions
- Era distributions
- Diversity scores
- Metadata coverage
- Full playlist statistics

### Playlist Detail purpose

> **Use + Manage**

It should focus on:

- Playlist identity
- Cover
- Compact song/duration summary
- Play on YouTube
- Queue
- Playlist Studio
- Export
- Songs
- Add/remove/reorder
- Playlist management
- Lightweight context only

---

# 9. Issue 8 — Music DNA should own analytics

Music DNA is the dedicated:

> **Understand + Analyze**

area.

It should contain:

- Full library analytics
- Full playlist analytics
- Artists
- Genres
- Languages
- Moods
- Eras
- Metadata coverage
- Diversity
- Distribution charts
- Music DNA clusters
- Other analytical views

## Playlist analytics interaction

Music DNA should provide a playlist selector/dropdown.

Example:

`Analyze: [ My Entire Library ▼ ]`

or:

`[ Select Playlist ▼ ]`

Options:

- Z--Punjabi
- Party
- Workout
- Punjabi Favorites
- etc.

When the user chooses a playlist, Music DNA displays the full analytics for that playlist.

### Information architecture

Playlist Detail:
> What do I want to do with this playlist?

Music DNA:
> What can I learn about my music or this playlist?

Playlist Studio:
> How do I change/improve this playlist?

Discover:
> What music should I find?

Ask PMIS:
> Ask the system anything.

---

# 10. Current UI/UX product structure

The intended global PMIS shell is:

- Home
- Discover
- My Library
  - All Songs
  - Playlists
  - Artists
  - Genres
- Create
  - Playlist Studio
  - Smart Queue
- Understand
  - Ask PMIS
  - Music DNA
- YouTube
  - Import
  - Sync

A persistent Ask PMIS interaction may be present where practical.

---

# 11. Intended screen roles from the UX blueprint

## Home

Purpose:

> What can I do with my music right now?

Should emphasize:

- Discover
- Create
- Ask PMIS
- Recently Added
- Playlists
- Intelligent suggestions

Not database statistics.

## Discover

Natural-language discovery.

Examples:

- “30 energetic Punjabi songs for a house party”
- “Songs similar to my Party playlist”
- “Find hidden gems I haven't heard recently”
- “Give me songs that gradually increase in energy”

Discovery should support conversational refinement.

## Discover Results

Show recommended songs with actions:

- Play on YouTube
- Add
- Queue
- Create Playlist
- Add to Existing Playlist

Refinement examples:

- More AP Dhillon
- Less repetitive
- More energetic
- Add classics
- Make it 50 songs

## My Library

Library hub with:

- All Songs
- Playlists
- Artists
- Genres

## All Songs

Existing table remains useful.

Important desired columns:

- Song
- Artist
- Genre
- Year
- Playlist(s)

Playlist membership should be visible.

Song actions:

- Play on YouTube
- Add to Playlist
- Find Similar
- View Details
- Eventually Ask PMIS about this song

## Playlist Collection

Show imported playlists and PMIS-created playlists.

Playlist card can show:

- Cover
- Name
- Song count
- Duration
- Compact contextual metadata

## Playlist Detail

Focus on managing and using the playlist.

Actions:

- Play on YouTube
- Queue
- Edit in Playlist Studio
- Export to YouTube
- Manage/Delete

Do not turn this page into a full analytics dashboard.

## Playlist Songs

Show songs with:

- Multi-select
- Remove
- Add to Playlist
- Move
- Eventually drag-and-drop reorder

## Playlist Studio

A major creation/editing workspace.

Left:
- Playlist songs
- Reorder/remove

Right:
- Playlist Copilot

Potential actions:

- Make it more energetic
- Add 10 songs
- Remove repetitive songs
- Add more of an artist
- Improve transitions
- Free-text instruction

## AI Playlist Creation

User describes desired playlist.

Controls can include:

- Song count
- Duration
- Custom requirements

The generated playlist should be reviewed before saving.

## AI Playlist Review

Should NOT automatically save.

User should be able to:

- Remove songs
- Add songs
- Reorder
- Review AI suggestions
- Save
- Continue editing

## Smart Queue

Build a listening session.

Controls can include:

- Number of songs
- Duration
- Smooth transitions
- Avoid repeated artists
- Maintain energy

Existing Smart Queue backend already supports target duration, maximum track count and transition smoothing.

Playback still hands off to YouTube.

## Ask PMIS

Global intelligence experience.

Answers should lead to actions, not just text.

Example:
- Create playlist
- Find similar artists
- Show songs

## Music DNA

Dedicated analytics and understanding area.

It should eventually support:

- Library-level Music DNA
- Playlist-level analytics
- Playlist selector
- Taste clusters
- Insights
- Discovery links

## YouTube Import

The intended improved flow is:

Paste YouTube playlist
→ Preview
→ Review tracks
→ Select
→ Import
→ Completion

Preview should show:

- New
- Existing
- Duplicate
- Problem

## YouTube Sync

Should show:

- Connected state
- Playlist sync status
- Last synced
- Sync actions

---

# 12. Important product philosophy decisions

## Do not add features just because they are technically possible.

PMIS already has substantial backend intelligence.

The current challenge is:

> Make existing capabilities reliable, coherent, and useful.

## Do not expose raw backend analytics everywhere.

Analytics belong in Music DNA.

## Do not build a PMIS music player.

YouTube is the playback layer.

## Do not treat YouTube metadata as authoritative.

Use external structured metadata sources and cross-verification.

## Do not treat compound artist strings as individual artist identities.

Normalize artists structurally.

## Do not blindly overwrite metadata.

Use matching, provenance and confidence.

---

# 13. Most important current problem hierarchy

### Critical

1. Recommendation quality
2. Metadata completeness
3. Multiple-artist normalization
4. Clear YouTube playback behavior

### High

5. Playlist deletion/management
6. Playlist Detail information hierarchy
7. Analytics separation into Music DNA

---

# 14. What NOT to do next

Do NOT immediately ask Antigravity to:

- Rewrite the entire project
- Redesign every screen
- Rebuild the recommendation engine
- Rebuild the database
- Build a music player
- Implement every feature in the UI blueprint at once
- Add all future AI features simultaneously

This would create unnecessary risk.

---

# 15. Recommended next work sequence

Before implementation:

### Step A — Finish issue discovery

Continue collecting all issues the user sees in the current product.

### Step B — Consolidate issues

Group them into:

1. Data / metadata
2. Recommendation / intelligence
3. Playlist management
4. UX / UI
5. YouTube integration
6. Analytics / Music DNA
7. Architecture / reliability

### Step C — Decide what is a bug vs architectural change vs future feature

Not everything needs immediate implementation.

### Step D — Design consolidated solution

Especially:

- Metadata Resolution Architecture
- Artist normalization
- Recommendation improvements
- Playlist UX cleanup
- Music DNA analytics separation
- YouTube playback behavior

### Step E — Only then create tightly scoped Antigravity implementation prompts

Each implementation phase should have explicit:

- Scope
- Files allowed to change
- Files not to change
- Acceptance criteria
- Tests
- Verification steps

---

# 16. Current working product boundary

PMIS should ultimately feel like:

```text
              PMIS
                │
     ┌──────────┼──────────┐
     │          │          │
 Discover    Understand   Create
     │          │          │
     └──────────┼──────────┘
                │
             Manage
                │
                ▼
             YouTube
             Playback
```

PMIS owns:

- Intelligence
- Library
- Metadata
- Search
- Recommendations
- Playlist creation
- Playlist management
- Queue planning
- Analytics
- Music DNA

YouTube owns:

- Actual playback

---

# 17. Current session status

We are NOT at the implementation stage for these newly identified issues yet.

The immediate objective is to finish documenting all problems.

Once the user says the issue list is complete:

1. Review every issue
2. Remove duplicates
3. Prioritize
4. Map each issue to a solution
5. Identify backend vs frontend changes
6. Design implementation phases
7. Create concise Antigravity prompts
8. Test each phase before moving to the next

---

# 18. Key files / references

Current UI/UX baseline:

`PMIS-2.0-—-Screen-by-Screen-UI-UX-Blueprint.txt`

Current explicit issue list:

`Issues-Avanish-Listed.txt`

Important backend modules:

- `enricher.py`
- `fetcher.py`
- `deduplicator.py`
- `repositories.py`
- `query_parser.py`
- `retrieval.py`
- `ranking.py`
- `recommender.py`
- `smart_queue.py`
- `music_dna.py`
- `library_analytics.py`
- `youtube_client.py`

---

# 19. One-line handover

> **PMIS has a strong backend foundation, but the current product suffers mainly from poor recommendation quality, incomplete metadata, incorrect compound-artist modeling, unclear YouTube playback, missing playlist management, and an overly analytics-heavy Playlist Detail page. The agreed direction is to improve metadata through external music databases/cross-verification, normalize artists structurally, send playback directly to YouTube, keep Playlist Detail focused on use/manage, and move full playlist analytics into Music DNA with a playlist selector. Finish issue discovery before implementation.**
