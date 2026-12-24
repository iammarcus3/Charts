"""Build a normalized Music Vault from raw ZeroCharts listening-history JSON files.

Bracketed album editions and bracketed song-version annotations are normalized into
canonical identities before chart generation. Every bracketed source song title is
also recorded in an audit report; meaningful parenthetical title text is preserved.
Fuzzy title similarity remains review-only.
"""
from __future__ import annotations

import json
import hashlib
import os
import re
import tempfile
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from import_data import ingest_zerocharts_file
from normalize_metadata import generate_deterministic_id, normalize_text

RAW_DIR = Path("raw/listening_history")
VAULT_DIR = Path("vault")
REPORTS_DIR = Path("reports")
MIN_ALBUM_TRACKS = 3
FUZZY_REVIEW_THRESHOLD = 0.70


def _json_dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=False)
        handle.write("\n")


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _atomic_write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _deduplicate_events(events: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Deduplicate only exact same canonical track + non-empty timestamp events."""
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    removed = 0
    for event in events:
        timestamp = event.get("timestamp")
        track_id = event.get("track_id")
        if timestamp is None or not str(timestamp).strip():
            output.append(event)
            continue
        key = (str(track_id), str(timestamp).strip())
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        output.append(event)
    output.sort(key=lambda e: (str(e.get("timestamp") or ""), str(e.get("event_id") or "")))
    return output, removed


def generate_event_id(track_id: str, timestamp: Any) -> str:
    from normalize_metadata import generate_deterministic_id
    return generate_deterministic_id("event", track_id, str(timestamp).strip())


def _merge_approved_mutt_family(
    artists: dict[str, dict[str, Any]],
    albums: dict[str, dict[str, Any]],
    tracks: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Consolidate the explicitly approved Leon Thomas / Chris Brown MUTT family.

    This is an exact, opt-in metadata rule, not fuzzy matching: the original MUTT
    and the CB Remix metadata variants become one jointly credited chart entity.
    Other MUTT remixes, including the Freddie Gibbs remix, remain separate.
    """
    approved_titles = {
        "mutt",
        "mutt cb remix",
        "mutt feat chris brown cb remix",
    }
    approved_artist_names = {
        "leon thomas",
        "leon thomas and chris brown",
        "leon thomas chris brown",
        "leon thomas feat chris brown",
    }
    eligible_artist_ids = {
        artist_id for artist_id, artist in artists.items()
        if normalize_text(artist.get("name", "")) in approved_artist_names
    }
    source_ids = sorted(
        track_id for track_id, track in tracks.items()
        if str(track.get("primary_artist_id", "")) in eligible_artist_ids
        and normalize_text(track.get("title", "")) in approved_titles
    )
    if not source_ids:
        return []

    canonical_artist_name = "Leon Thomas & Chris Brown"
    canonical_artist_id = generate_deterministic_id("artist", canonical_artist_name)
    # Keep the collaboration as the track's billing identity while explicitly
    # recording both individual artist credits for every artist-facing page.
    leon_artist_id = generate_deterministic_id("artist", "Leon Thomas")
    chris_artist_id = generate_deterministic_id("artist", "Chris Brown")
    artists.setdefault(leon_artist_id, {
        "id": leon_artist_id,
        "name": "Leon Thomas",
        "normalized_name": normalize_text("Leon Thomas"),
        "aliases": [],
    })
    artists.setdefault(chris_artist_id, {
        "id": chris_artist_id,
        "name": "Chris Brown",
        "normalized_name": normalize_text("Chris Brown"),
        "aliases": [],
    })
    artists.setdefault(canonical_artist_id, {
        "id": canonical_artist_id,
        "name": canonical_artist_name,
        "normalized_name": normalize_text(canonical_artist_name),
        "aliases": [],
    })
    canonical_track_id = generate_deterministic_id(
        "track", canonical_artist_name, "MUTT"
    )

    album_ids: set[str] = set()
    aliases: set[str] = set()
    for track_id in source_ids:
        track = tracks[track_id]
        album_ids.update(str(x) for x in track.get("album_ids", []) if x)
        if track.get("album_id"):
            album_ids.add(str(track["album_id"]))
        for title in [track.get("title"), *track.get("aliases", [])]:
            if title and title != "MUTT":
                aliases.add(str(title))

    # Include an already-canonical record if this rule is run again.
    existing = tracks.get(canonical_track_id)
    if existing:
        album_ids.update(str(x) for x in existing.get("album_ids", []) if x)
        if existing.get("album_id"):
            album_ids.add(str(existing["album_id"]))
        aliases.update(
            str(x) for x in [existing.get("title"), *existing.get("aliases", [])]
            if x and x != "MUTT"
        )

    for track_id in source_ids:
        if track_id != canonical_track_id:
            tracks.pop(track_id, None)

    canonical = {
        "id": canonical_track_id,
        "title": "MUTT",
        "normalized_title": "mutt",
        "primary_artist_id": canonical_artist_id,
        "credited_artist_ids": [leon_artist_id, chris_artist_id],
        "album_ids": sorted(album_ids),
        "aliases": sorted(aliases, key=str.casefold),
        "source_titles": ["MUTT", *sorted(aliases, key=str.casefold)],
    }
    if canonical["album_ids"]:
        canonical["album_id"] = canonical["album_ids"][0]
    tracks[canonical_track_id] = canonical

    remap = {track_id: canonical_track_id for track_id in source_ids}
    for album in albums.values():
        ids = album.get("track_ids", [])
        if not isinstance(ids, list):
            ids = [ids]
        album["track_ids"] = sorted({
            remap.get(str(x.get("id", x.get("track_id", "")) if isinstance(x, dict) else x),
                      str(x.get("id", x.get("track_id", "")) if isinstance(x, dict) else x))
            for x in ids
        })

    for event in events:
        old_id = str(event.get("track_id", ""))
        if old_id in remap:
            event["track_id"] = canonical_track_id
            timestamp = event.get("timestamp")
            if timestamp is not None and str(timestamp).strip():
                event["event_id"] = generate_event_id(canonical_track_id, timestamp)

    return [{
        "canonical_track_id": canonical_track_id,
        "canonical_title": "MUTT",
        "artist_id": canonical_artist_id,
        "source_track_ids_merged": source_ids,
        "source_titles_merged": ["MUTT", *sorted(aliases, key=str.casefold)],
        "action": "explicitly_approved_leon_thomas_chris_brown_mutt_family",
    }]



def _merge_approved_dont_remind_me_family(
    artists: dict[str, dict[str, Any]],
    albums: dict[str, dict[str, Any]],
    tracks: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge confirmed Amber Mark / Anderson .Paak metadata variants.

    This is a narrowly approved recording-family rule for the exact title
    'Don't Remind Me'. It covers solo-lead and jointly billed source credits,
    but never touches same-title tracks by unrelated artists.
    """
    import re

    canonical_title = "Don't Remind Me"
    target_names = {"amber mark", "anderson paak"}
    def names_for(track: dict[str, Any]) -> set[str]:
        ids = set(track.get("credited_artist_ids", []))
        if track.get("primary_artist_id"):
            ids.add(track["primary_artist_id"])
        names: set[str] = set()
        for artist_id in ids:
            raw = str(artists.get(str(artist_id), {}).get("name", "")).strip()
            if not raw:
                continue
            for part in re.split(r"\s*(?:,|&|\band\b)\s*", raw, flags=re.IGNORECASE):
                key = normalize_text(part)
                if key:
                    names.add(key)
        return names

    source_ids = sorted(
        track_id for track_id, track in tracks.items()
        if normalize_text(track.get("title", "")) == normalize_text(canonical_title)
        and names_for(track)
        and names_for(track).issubset(target_names)
        and "amber mark" in names_for(track)
    )
    if len(source_ids) < 2:
        return []

    canonical_artist_name = "Amber Mark & Anderson .Paak"
    canonical_artist_id = generate_deterministic_id("artist", canonical_artist_name)
    amber_artist_id = generate_deterministic_id("artist", "Amber Mark")
    paak_artist_id = generate_deterministic_id("artist", "Anderson .Paak")
    for artist_id, name in (
        (amber_artist_id, "Amber Mark"),
        (paak_artist_id, "Anderson .Paak"),
        (canonical_artist_id, canonical_artist_name),
    ):
        artists.setdefault(artist_id, {
            "id": artist_id,
            "name": name,
            "normalized_name": normalize_text(name),
            "aliases": [],
        })

    canonical_track_id = generate_deterministic_id("track", canonical_artist_name, canonical_title)
    album_ids: set[str] = set()
    aliases: set[str] = set()
    source_titles: set[str] = {canonical_title}
    for track_id in source_ids:
        track = tracks[track_id]
        album_ids.update(str(x) for x in track.get("album_ids", []) if x)
        if track.get("album_id"):
            album_ids.add(str(track["album_id"]))
        for value in [track.get("title"), *track.get("aliases", []), *track.get("source_titles", [])]:
            if value:
                source_titles.add(str(value))
                if str(value) != canonical_title:
                    aliases.add(str(value))

    existing = tracks.get(canonical_track_id)
    if existing:
        album_ids.update(str(x) for x in existing.get("album_ids", []) if x)
        if existing.get("album_id"):
            album_ids.add(str(existing["album_id"]))
        aliases.update(str(x) for x in existing.get("aliases", []) if x and x != canonical_title)
        source_titles.update(str(x) for x in existing.get("source_titles", []) if x)

    for track_id in source_ids:
        if track_id != canonical_track_id:
            tracks.pop(track_id, None)

    canonical = {
        "id": canonical_track_id,
        "title": canonical_title,
        "normalized_title": normalize_text(canonical_title),
        "primary_artist_id": canonical_artist_id,
        "credited_artist_ids": [amber_artist_id, paak_artist_id],
        "album_ids": sorted(album_ids),
        "aliases": sorted(aliases, key=str.casefold),
        "source_titles": sorted(source_titles, key=str.casefold),
        "canonicalization_rule": "approved_amber_mark_anderson_paak_dont_remind_me_family",
    }
    if canonical["album_ids"]:
        canonical["album_id"] = canonical["album_ids"][0]
    tracks[canonical_track_id] = canonical

    remap = {track_id: canonical_track_id for track_id in source_ids}
    for album in albums.values():
        raw_ids = album.get("track_ids", [])
        if not isinstance(raw_ids, list):
            raw_ids = [raw_ids]
        album["track_ids"] = sorted({
            remap.get(str(item.get("id", item.get("track_id", "")) if isinstance(item, dict) else item),
                      str(item.get("id", item.get("track_id", "")) if isinstance(item, dict) else item))
            for item in raw_ids
        })
    for event in events:
        old_id = str(event.get("track_id", ""))
        if old_id in remap:
            event["track_id"] = canonical_track_id
            timestamp = event.get("timestamp")
            if timestamp is not None and str(timestamp).strip():
                event["event_id"] = generate_event_id(canonical_track_id, timestamp)

    return [{
        "canonical_track_id": canonical_track_id,
        "canonical_title": canonical_title,
        "artist_id": canonical_artist_id,
        "source_track_ids_merged": source_ids,
        "source_titles_merged": sorted(source_titles, key=str.casefold),
        "action": "explicitly_approved_amber_mark_anderson_paak_dont_remind_me_family",
    }]

def _fuzzy_track_candidates(tracks: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Report same-artist near-matches from the review floor up to 80%."""
    by_artist: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for track in tracks.values():
        by_artist[str(track.get("primary_artist_id", ""))].append(track)
    candidates: list[dict[str, Any]] = []
    for artist_id, artist_tracks in by_artist.items():
        artist_tracks.sort(key=lambda t: (str(t.get("normalized_title", "")), str(t["id"])))
        for i, left in enumerate(artist_tracks):
            left_title = str(left.get("normalized_title", ""))
            for right in artist_tracks[i + 1:]:
                right_title = str(right.get("normalized_title", ""))
                if not left_title or not right_title or left_title == right_title:
                    continue
                score = SequenceMatcher(None, left_title, right_title).ratio()
                if score >= FUZZY_REVIEW_THRESHOLD:
                    candidates.append({
                        "entity_type": "track",
                        "artist_id": artist_id,
                        "track_a_id": left["id"],
                        "track_a_title": left["title"],
                        "track_b_id": right["id"],
                        "track_b_title": right["title"],
                        "similarity": round(score, 4),
                        "action": "review_candidate_below_80_percent_auto_merge_threshold",
                    })
    candidates.sort(key=lambda c: (-c["similarity"], c["track_a_title"].casefold(), c["track_b_title"].casefold()))
    return candidates

def _cross_artist_exact_title_candidates(
    tracks: dict[str, dict[str, Any]],
    artists: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Find exact-title track identities split across different artist-credit records.

    This is deliberately a review report, not an automatic merge: common song titles
    can belong to unrelated recordings. Credit overlap and co-billed name components
    raise confidence but do not by themselves prove recording identity.
    """
    import re

    def credit_names(track: dict[str, Any]) -> set[str]:
        ids = set(track.get("credited_artist_ids", []))
        if track.get("primary_artist_id"):
            ids.add(track["primary_artist_id"])
        names: set[str] = set()
        for artist_id in ids:
            name = str(artists.get(artist_id, {}).get("name", "")).strip()
            if not name:
                continue
            for part in re.split(r"\s*(?:,|&|\band\b)\s*", name):
                normalized = normalize_text(part)
                if normalized:
                    names.add(normalized)
        return names

    by_title: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for track in tracks.values():
        title = str(track.get("normalized_title") or normalize_text(track.get("title", "")))
        if title and len(title) >= 4:
            by_title[title].append(track)

    candidates: list[dict[str, Any]] = []
    for title, title_tracks in by_title.items():
        title_tracks.sort(key=lambda item: str(item.get("id", "")))
        if len(title_tracks) < 2:
            continue
        for index, left in enumerate(title_tracks):
            left_credits = credit_names(left)
            for right in title_tracks[index + 1:]:
                if left.get("primary_artist_id") == right.get("primary_artist_id"):
                    continue
                right_credits = credit_names(right)
                overlap = sorted(left_credits & right_credits)
                candidates.append({
                    "entity_type": "track",
                    "match_type": "exact_title_cross_artist_credit",
                    "normalized_title": title,
                    "track_a_id": left["id"],
                    "track_a_title": left.get("title", ""),
                    "track_a_primary_artist_id": left.get("primary_artist_id"),
                    "track_a_credit_names": sorted(left_credits),
                    "track_b_id": right["id"],
                    "track_b_title": right.get("title", ""),
                    "track_b_primary_artist_id": right.get("primary_artist_id"),
                    "track_b_credit_names": sorted(right_credits),
                    "shared_artist_credits": overlap,
                    "confidence_hint": "shared_artist_credit" if overlap else "same_title_only",
                    "action": "review_recording_identity_no_automatic_merge",
                })

    candidates.sort(key=lambda row: (
        0 if row["shared_artist_credits"] else 1,
        row["normalized_title"],
        row["track_a_id"],
        row["track_b_id"],
    ))
    return candidates


def build() -> dict[str, Any]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    raw_files = sorted(p for p in RAW_DIR.glob("*.json") if p.is_file())
    all_artists: dict[str, dict[str, Any]] = {}
    all_albums: dict[str, dict[str, Any]] = {}
    all_tracks: dict[str, dict[str, Any]] = {}
    all_events: list[dict[str, Any]] = []
    input_errors: list[dict[str, str]] = []

    for file_path in raw_files:
        print(f"Processing {file_path}...")
        try:
            artists, albums, tracks, events = ingest_zerocharts_file(file_path)
        except Exception as exc:
            input_errors.append({"file": str(file_path), "error": f"{type(exc).__name__}: {exc}"})
            continue

        # Merge exact deterministic IDs. Collect aliases and relationships rather than
        # overwriting records from earlier files.
        for artist_id, artist in artists.items():
            if artist_id not in all_artists:
                all_artists[artist_id] = artist
            else:
                existing = all_artists[artist_id]
                for alias in [artist.get("name"), *artist.get("aliases", [])]:
                    if alias and alias != existing["name"] and alias not in existing.setdefault("aliases", []):
                        existing["aliases"].append(alias)

        for album_id, album in albums.items():
            if album_id not in all_albums:
                all_albums[album_id] = album
            else:
                existing = all_albums[album_id]
                if album.get("release_date") and not existing.get("release_date"):
                    existing["release_date"] = album["release_date"]
                for track_id in album.get("track_ids", []):
                    if track_id not in existing.setdefault("track_ids", []):
                        existing["track_ids"].append(track_id)
                for field in ("source_titles", "edition_labels"):
                    for label in album.get(field, []):
                        if label not in existing.setdefault(field, []):
                            existing[field].append(label)

        for track_id, track in tracks.items():
            if track_id not in all_tracks:
                all_tracks[track_id] = track
            else:
                existing = all_tracks[track_id]
                if track.get("release_date") and not existing.get("release_date"):
                    existing["release_date"] = track["release_date"]
                for album_id in track.get("album_ids", []):
                    if album_id not in existing.setdefault("album_ids", []):
                        existing["album_ids"].append(album_id)
                for alias in [track.get("title"), *track.get("aliases", [])]:
                    if alias and alias != existing["title"] and alias not in existing.setdefault("aliases", []):
                        existing["aliases"].append(alias)
                for source_title in track.get("source_titles", [track.get("title"), *track.get("aliases", [])]):
                    if source_title and source_title not in existing.setdefault("source_titles", []):
                        existing["source_titles"].append(source_title)
                for credited_id in track.get("credited_artist_ids", []):
                    if credited_id not in existing.setdefault("credited_artist_ids", [existing.get("primary_artist_id")]):
                        existing["credited_artist_ids"].append(credited_id)
        all_events.extend(events)

    # Apply the explicitly approved MUTT consolidation before event deduplication,
    # chart generation, and album/track relationship validation.
    approved_track_merges = _merge_approved_mutt_family(
        all_artists, all_albums, all_tracks, all_events
    )

    approved_track_merges.extend(_merge_approved_dont_remind_me_family(
        all_artists, all_albums, all_tracks, all_events
    ))

    # Fail closed if an approved MUTT source family is present but does not
    # consolidate to exactly one canonical track. Small isolated unit-test
    # fixtures and future datasets without this song must still build normally.
    if any(
        merge.get("action") == "explicitly_approved_leon_thomas_chris_brown_mutt_family"
        for merge in approved_track_merges
    ):
        mutt_artist_id = generate_deterministic_id("artist", "Leon Thomas & Chris Brown")
        mutt_tracks = [
            track for track in all_tracks.values()
            if track.get("primary_artist_id") == mutt_artist_id
            and normalize_text(track.get("title", "")) == "mutt"
        ]
        if len(mutt_tracks) != 1:
            raise RuntimeError(
                "MUTT consolidation validation failed: expected exactly one "
                f"Leon Thomas & Chris Brown MUTT track, found {len(mutt_tracks)}."
            )
        mutt_track_id = mutt_tracks[0]["id"]
        mutt_event_count = sum(1 for event in all_events if event.get("track_id") == mutt_track_id)
        if mutt_event_count == 0:
            raise RuntimeError("MUTT consolidation validation failed: canonical track has no listening events.")

    # Unknown Album is a prohibited placeholder and must never enter the published vault.
    banned_album_ids = {
        album_id for album_id, album in all_albums.items()
        if str(album.get("title", "")).strip().casefold() == "unknown album"
    }
    for album_id in banned_album_ids:
        all_albums.pop(album_id, None)

    # The banned placeholder is not a real release. Remove its album attribution
    # from tracks and individual plays, but preserve every listening event and
    # the canonical track itself. The raw source file remains unchanged for audit.
    for track in all_tracks.values():
        track["album_ids"] = [
            album_id for album_id in track.get("album_ids", [])
            if album_id not in banned_album_ids
        ]
    for event in all_events:
        if event.get("album_id") in banned_album_ids:
            event.pop("album_id", None)

    # Fuzzy title similarity is diagnostic only. Similar strings can be different
    # recordings (for example Live, Remix, Radio Edit, remasters, or unrelated
    # titles with a coincidental high character ratio). Only deterministic canonical
    # identities and explicitly approved recording-family rules may merge tracks.
    track_id_remap = {track_id: track_id for track_id in all_tracks}
    song_merge_report: list[dict[str, Any]] = list(approved_track_merges)
    for album in all_albums.values():
        album["track_ids"] = sorted({
            track_id_remap.get(str(track_id), str(track_id))
            for track_id in album.get("track_ids", [])
        })

    # Ensure bidirectional album/track relationships are complete.
    for album in all_albums.values():
        album["track_ids"] = sorted(set(album.get("track_ids", [])))
    for track in all_tracks.values():
        track["album_ids"] = sorted(set(track.get("album_ids", [])))
        for album_id in track["album_ids"]:
            if album_id in all_albums and track["id"] not in all_albums[album_id]["track_ids"]:
                all_albums[album_id]["track_ids"].append(track["id"])
        track["album_ids"] = sorted(track["album_ids"])
        if track["album_ids"]:
            track["album_id"] = track["album_ids"][0]

    # Remove references to absent entities and record integrity problems.
    integrity_issues: list[dict[str, Any]] = []
    for track in all_tracks.values():
        artist_id = track.get("primary_artist_id")
        if artist_id not in all_artists:
            integrity_issues.append({"type": "missing_track_artist", "track_id": track["id"], "artist_id": artist_id})
        valid_album_ids = [aid for aid in track.get("album_ids", []) if aid in all_albums]
        for aid in track.get("album_ids", []):
            if aid not in all_albums:
                integrity_issues.append({"type": "missing_track_album", "track_id": track["id"], "album_id": aid})
        track["album_ids"] = valid_album_ids
        if valid_album_ids:
            track["album_id"] = valid_album_ids[0]
        else:
            track.pop("album_id", None)

    all_events, duplicate_event_count = _deduplicate_events(all_events)
    invalid_events = []
    valid_events = []
    for event in all_events:
        if event.get("track_id") not in all_tracks:
            invalid_events.append({**event, "validation_error": "track_id_not_found"})
        else:
            valid_events.append(event)
    all_events = valid_events

    # Album eligibility counts distinct canonical track IDs, not play counts or aliases.
    eligible_albums: dict[str, dict[str, Any]] = {}
    ineligible_releases: list[dict[str, Any]] = []
    for album_id, album in all_albums.items():
        distinct_track_ids = sorted({tid for tid in album.get("track_ids", []) if tid in all_tracks})
        album["track_ids"] = distinct_track_ids
        count = len(distinct_track_ids)
        if count >= MIN_ALBUM_TRACKS:
            eligible_albums[album_id] = album
        else:
            ineligible_releases.append({
                "id": album_id,
                "title": album.get("title", "Unknown Album"),
                "primary_artist_id": album.get("primary_artist_id"),
                "track_count": count,
                "track_ids": distinct_track_ids,
                "exclusion_reason": f"Fewer than {MIN_ALBUM_TRACKS} distinct canonical tracks",
            })
    ineligible_releases.sort(key=lambda row: (str(row["title"]).casefold(), row["id"]))

    fuzzy_candidates = _fuzzy_track_candidates(all_tracks)
    cross_artist_candidates = _cross_artist_exact_title_candidates(all_tracks, all_artists)

    # Every source song title containing (...) or [...] is explicitly audited.
    # Recognized version/edition labels have already been removed from the canonical
    # identity by canonical_track_title(); meaningful title text remains intact and
    # is surfaced for review rather than silently destroyed.
    bracketed_track_title_report: list[dict[str, Any]] = []
    for track in all_tracks.values():
        source_titles = track.get("source_titles") or [track.get("title"), *track.get("aliases", [])]
        seen_source_titles: set[str] = set()
        for source_title in source_titles:
            source_title = str(source_title or "").strip()
            if not source_title or source_title in seen_source_titles:
                continue
            seen_source_titles.add(source_title)
            annotations = re.findall(r"\([^()]*\)|\[[^\[\]]*\]", source_title)
            if not annotations:
                continue
            normalized_source = normalize_text(source_title)
            normalized_canonical = normalize_text(track.get("title", ""))
            if normalized_source != normalized_canonical:
                resolution = "version_or_credit_annotation_normalized_to_canonical_song"
            elif re.search(r"\b(?:feat(?:uring)?|ft)\.?\b", source_title, flags=re.IGNORECASE):
                resolution = "featured_credit_normalized"
            else:
                resolution = "meaningful_parenthetical_title_retained_for_review"
            bracketed_track_title_report.append({
                "track_id": track["id"],
                "artist_id": track.get("primary_artist_id"),
                "source_title": source_title,
                "bracketed_annotations": annotations,
                "canonical_title": track.get("title", ""),
                "flagged": True,
                "resolution": resolution,
            })
    bracketed_track_title_report.sort(key=lambda row: (
        str(row["canonical_title"]).casefold(),
        str(row["source_title"]).casefold(),
        str(row["track_id"]),
    ))

    album_family_report = []
    for album in all_albums.values():
        source_titles = sorted(set(album.get("source_titles", [])), key=str.casefold)
        edition_labels = sorted(set(album.get("edition_labels", [])), key=str.casefold)
        if len(source_titles) > 1 or edition_labels:
            album_family_report.append({
                "canonical_album_id": album["id"],
                "canonical_title": album.get("title", "Unknown Album"),
                "primary_artist_id": album.get("primary_artist_id"),
                "source_titles_merged": source_titles,
                "edition_labels_merged": edition_labels,
                "distinct_canonical_track_count": len(set(album.get("track_ids", []))),
                "action": "merged_bracketed_or_edition_variant_into_parent_album_family",
            })
    album_family_report.sort(key=lambda row: (str(row["canonical_title"]).casefold(), row["canonical_album_id"]))

    validation = {
        "status": "failed" if input_errors or integrity_issues or invalid_events else "success",
        "raw_files_found": len(raw_files),
        "raw_files_failed": len(input_errors),
        "integrity_issue_count": len(integrity_issues),
        "invalid_event_count": len(invalid_events),
        "duplicate_events_removed": duplicate_event_count,
        "fuzzy_candidates_for_review": len(fuzzy_candidates),
        "cross_artist_exact_title_candidates_for_review": len(cross_artist_candidates),
        "bracketed_track_titles_flagged": len(bracketed_track_title_report),
        "bracketed_track_titles_requiring_manual_review": sum(
            1 for row in bracketed_track_title_report
            if row["resolution"] == "meaningful_parenthetical_title_retained_for_review"
        ),
        "song_families_merged": len(song_merge_report),
        "album_families_consolidated": len(album_family_report),
        "notes": [
            "All parenthesized (...) and bracketed [...] album-title annotations are removed for album-family matching; source titles are preserved.",
            "Original release titles and edition labels are preserved in album source_titles and edition_labels and reports/album_family_merges.json.",
            "Distinct canonical track IDs are unioned across editions, preserving unique deluxe bonus tracks without double-counting repeated tracks.",
            "Track identity uses canonical lead-artist/title keys; explicit feat./ft./featuring/with credits are normalized into credits.",
            "Bracketed recording/release annotations including 12-inch, Live, Radio Edit, Remix, Remaster, Instrumental, Single Version and 45 Version are removed from song identity and merged into the canonical song before chart generation.",
            "Every source track title containing parentheses or square brackets is listed in reports/bracketed_track_title_audit.json with its canonical title and resolution; meaningful parenthetical title text is retained and flagged rather than silently deleted.",
            "Fuzzy title-similarity candidates remain review-only; bracket-label normalization is exact metadata canonicalization, not fuzzy matching.",
            "The Leon Thomas / Chris Brown MUTT family is consolidated to one jointly credited MUTT track.",
        ],
    }

    # Do not replace a valid prior vault when input parsing or referential validation fails.
    _atomic_write_json(REPORTS_DIR / "input_errors.json", input_errors)
    _atomic_write_json(REPORTS_DIR / "integrity_issues.json", integrity_issues)
    _atomic_write_json(REPORTS_DIR / "invalid_events.json", invalid_events)
    _atomic_write_json(REPORTS_DIR / "duplicate_candidates.json", fuzzy_candidates)
    _atomic_write_json(REPORTS_DIR / "cross_artist_duplicate_candidates.json", cross_artist_candidates)
    _atomic_write_json(REPORTS_DIR / "bracketed_track_title_audit.json", bracketed_track_title_report)
    _atomic_write_json(REPORTS_DIR / "song_merges.json", song_merge_report)
    _atomic_write_json(REPORTS_DIR / "album_family_merges.json", album_family_report)
    _atomic_write_json(REPORTS_DIR / "validation_report.json", validation)

    if validation["status"] != "success":
        raise RuntimeError(
            "Vault build validation failed; existing vault files were not replaced. "
            f"See {REPORTS_DIR / 'validation_report.json'} and related reports."
        )

    # Stable output ordering for reproducible builds.
    artists_out = [all_artists[key] for key in sorted(all_artists)]

    # Assign labels to every artist. Top 50 assignments are fixed by rank;
    # all other artists get a stable pseudorandom label from the same pool.
    top_50_record_labels = {
        normalize_text("Mariah Carey"): "Columbia",
        normalize_text("Nicki Minaj"): "Republic",
        normalize_text("The Weeknd"): "Sony",
        normalize_text("Chris Brown"): "Republic",
        normalize_text("Janet Jackson"): "Republic",
        normalize_text("Madonna"): "Parkwood",
        normalize_text("Beyoncé"): "Sony",
        normalize_text("Doja Cat"): "Parkwood",
        normalize_text("Jenevieve"): "Sony",
        normalize_text("Omar Apollo"): "Columbia",
        normalize_text("Ava Max"): "Parkwood",
        normalize_text("Ella Mai"): "Republic",
        normalize_text("Drake"): "Parkwood",
        normalize_text("Rihanna"): "Republic",
        normalize_text("Mariah the Scientist"): "Epic",
        normalize_text("Khalid"): "Sony",
        normalize_text("Michael Jackson"): "Epic",
        normalize_text("Ariana Grande"): "Epic",
        normalize_text("Toni Braxton"): "Parkwood",
        normalize_text("Anita Baker"): "Columbia",
        normalize_text("Kendrick Lamar"): "Epic",
        normalize_text("Muni Long"): "Parkwood",
        normalize_text("Tyla"): "Parkwood",
        normalize_text("Tems"): "Sony",
        normalize_text("Sam Smith"): "Epic",
        normalize_text("Whitney Houston"): "Parkwood",
        normalize_text("Troye Sivan"): "Sony",
        normalize_text("SZA"): "Epic",
        normalize_text("Cardi B"): "Epic",
        normalize_text("Brent Faiyaz"): "Atlantic",
        normalize_text("Bruno Mars"): "Atlantic",
        normalize_text("Céline Dion"): "Atlantic",
        normalize_text("Billie Eilish"): "Atlantic",
        normalize_text("Aaliyah"): "Parkwood",
        normalize_text("Sade"): "Atlantic",
        normalize_text("Megan Thee Stallion"): "Parkwood",
        normalize_text("Sybil"): "Columbia",
        normalize_text("Victoria Monét"): "Sony",
        normalize_text("Jacquees"): "Epic",
        normalize_text("Don Toliver"): "Atlantic",
        normalize_text("Brandy"): "Sony",
        normalize_text("Sabrina Claudio"): "Atlantic",
        normalize_text("Kabza De Small & DJ Maphorisa"): "Epic",
        normalize_text("Kali Uchis"): "Epic",
        normalize_text("Harry Styles"): "Sony",
        normalize_text("Keith Sweat"): "Parkwood",
        normalize_text("Snoh Aalegra"): "Atlantic",
        normalize_text("TLC"): "Sony",
        normalize_text("Frank Ocean"): "Republic",
        normalize_text("Simply Red"): "Sony",
    }
    record_label_pool = ["Columbia", "Republic", "Sony", "Parkwood", "Epic", "Atlantic"]
    artist_label_records = []
    for artist in artists_out:
        artist_name = str(artist.get("name", ""))
        normalized_artist_name = str(artist.get("normalized_name") or normalize_text(artist_name))
        ranked_label = top_50_record_labels.get(normalized_artist_name)
        if ranked_label:
            record_label = ranked_label
            assignment = "top_50_ranked"
        else:
            artist_id = str(artist.get("id", ""))
            digest = hashlib.sha256(artist_id.encode("utf-8")).digest()
            record_label = record_label_pool[int.from_bytes(digest[:4], "big") % len(record_label_pool)]
            assignment = "random_pool"
        artist_label_records.append({
            "id": artist.get("id"),
            "name": artist_name,
            "record_label": record_label,
            "assignment": assignment,
        })
    top_50_assigned = sum(row["assignment"] == "top_50_ranked" for row in artist_label_records)
    expected_top_50_assigned = sum(
        str(artist.get("normalized_name") or normalize_text(artist.get("name", ""))) in top_50_record_labels
        for artist in artists_out
    )
    if top_50_assigned != expected_top_50_assigned or len(artist_label_records) != len(artists_out) or any(not row["record_label"] for row in artist_label_records):
        raise RuntimeError("Artist record-label assignment validation failed.")
    _atomic_write_json(VAULT_DIR / "artist_labels.json", {
        "version": 1,
        "generated_from": "vault/artists.json",
        "top_50_source": "Top 150 Artists sales ranking, 2018–2026; first 50 supplied labels",
        "random_assignment": "Stable pseudorandom assignment from the six-label pool, keyed by artist ID; remains consistent across rebuilds.",
        "record_label_pool": record_label_pool,
        "counts": {
            "total_artists": len(artist_label_records),
            "top_50_ranked": top_50_assigned,
            "randomly_assigned": len(artist_label_records) - top_50_assigned,
        },
        "artists": artist_label_records,
    })
    albums_out = [eligible_albums[key] for key in sorted(eligible_albums)]
    tracks_out = [all_tracks[key] for key in sorted(all_tracks)]
    manifest = {
        "settings": {
            "MIN_ALBUM_TRACKS": MIN_ALBUM_TRACKS,
            "FUZZY_REVIEW_THRESHOLD": FUZZY_REVIEW_THRESHOLD,
        },
        "record_counts": {
            "artists": len(artists_out),
            "eligible_albums": len(albums_out),
            "ineligible_releases": len(ineligible_releases),
            "all_albums": len(all_albums),
            "tracks": len(tracks_out),
            "listening_events": len(all_events),
            "fuzzy_candidates_for_review": len(fuzzy_candidates),
            "bracketed_track_titles_flagged": len(bracketed_track_title_report),
            "bracketed_track_titles_requiring_manual_review": sum(
                1 for row in bracketed_track_title_report
                if row["resolution"] == "meaningful_parenthetical_title_retained_for_review"
            ),
            "song_families_merged": len(song_merge_report),
        },
        "deduplication": {
            "duplicate_events_removed": duplicate_event_count,
            "method": "exact canonical track_id + exact non-empty timestamp",
            "fuzzy_metadata_matches_auto_merged": 0,
            "track_similarity_auto_merge_threshold": None,
            "album_family_consolidation": "all bracketed and parenthesized album-title annotations stripped for family matching; canonical track IDs unioned across family",
            "album_families_consolidated": len(album_family_report),
        },
        "build_status": "success",
    }

    _atomic_write_json(VAULT_DIR / "artists.json", artists_out)
    _atomic_write_json(VAULT_DIR / "albums.json", albums_out)
    _atomic_write_json(VAULT_DIR / "ineligible_releases.json", ineligible_releases)
    _atomic_write_json(VAULT_DIR / "tracks.json", tracks_out)
    _atomic_write_jsonl(VAULT_DIR / "listening_history.jsonl", all_events)
    _atomic_write_json(VAULT_DIR / "manifest.json", manifest)
    print(json.dumps(manifest, indent=2))
    return manifest


if __name__ == "__main__":
    build()

# Trigger a diagnostic rebuild so failed validation reports are captured in Actions.
