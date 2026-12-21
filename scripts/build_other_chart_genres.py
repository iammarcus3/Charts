"""Build compact, pre-ranked weekly charts for Other Chart Genres.

Reads the canonical Music Vault and saved genre tags once in GitHub Actions.
The website consumes only the resulting other_chart_genres.json file.
"""
from __future__ import annotations

import json
import os
import tempfile
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "vault"
OUTPUT = VAULT / "other_chart_genres.json"
TOP_N = 30
MIN_GENRE_SIZE = 30

GENRE_ORDER = [
    "Pop", "R&B", "Hip-hop / Rap", "Dance / Electronic", "Rock",
    "Alternative", "Indie Pop", "Soul", "Country", "Latin", "African",
]
GENRE_ALIASES = {
    "Pop": ["pop", "dance pop", "synthpop", "synth pop", "k pop", "j pop", "electropop", "art pop", "baroque pop", "power pop", "pop rock"],
    "R&B": ["r&b", "r and b", "rhythm and blues", "contemporary r b", "contemporary r&b", "alternative r&b", "quiet storm", "new jack swing"],
    "Hip-hop / Rap": ["hip hop", "hiphop", "rap", "trap", "drill", "boom bap"],
    "Dance / Electronic": ["electronic", "electronica", "edm", "dance", "house", "deep house", "techno", "trance", "disco", "dubstep", "drum and bass", "dnb", "electro", "ambient", "synthwave", "garage"],
    "Rock": ["rock", "classic rock", "hard rock", "soft rock", "punk rock", "progressive rock", "psychedelic rock", "pop rock"],
    "Alternative": ["alternative", "alternative rock", "alt rock", "indie rock", "grunge", "post punk", "new wave", "shoegaze", "emo"],
    "Indie Pop": ["indie pop", "indiepop", "twee pop", "bedroom pop", "dream pop"],
    "Soul": ["soul", "neo soul", "northern soul", "motown", "funk"],
    "Country": ["country", "country pop", "alt country", "americana", "bluegrass", "outlaw country"],
    "Latin": ["latin", "latin pop", "reggaeton", "salsa", "bachata", "cumbia", "merengue", "regional mexican"],
    "African": ["african", "afrobeats", "afrobeat", "afropop", "amapiano", "afro house", "afro soul", "afro fusion", "highlife", "mbalax", "kuduro", "south african house", "south african"],
}


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def as_map(value: Any) -> dict[str, dict[str, Any]]:
    if isinstance(value, list):
        return {str(row["id"]): row for row in value if isinstance(row, dict) and row.get("id") is not None}
    if isinstance(value, dict):
        return {str(key): row for key, row in value.items() if isinstance(row, dict)}
    raise ValueError("Expected a JSON array or object for Music Vault data.")


def timestamp_seconds(value: Any) -> int | None:
    if isinstance(value, dict):
        for key in ("uts", "timestamp", "played_at", "endTime", "ts", "date", "#text"):
            if key in value:
                result = timestamp_seconds(value[key])
                if result is not None:
                    return result
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number <= 0:
            return None
        return int(number / 1000 if number > 1e12 else number)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        try:
            number = float(value)
            return int(number / 1000 if number > 1e12 else number) if number > 0 else None
        except ValueError:
            pass
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return int(parsed.timestamp())
        except ValueError:
            return None
    return None


def friday_week_start(timestamp: int) -> date:
    played = datetime.fromtimestamp(timestamp, timezone.utc).date()
    return date.fromordinal(played.toordinal() - ((played.weekday() - 4) % 7))


def normalized_tag(value: Any) -> str:
    return " ".join(str(value or "").lower().replace("&", " and ").replace("/", " ").replace("_", " ").replace("-", " ").split())


def matches_genre(tags: list[str], genre: str) -> bool:
    normalized = [normalized_tag(tag) for tag in tags]
    aliases = [normalized_tag(alias) for alias in GENRE_ALIASES[genre]]
    matched = any(
        f" {alias} " in f" {tag} "
        for alias in aliases for tag in normalized
    )
    if genre == "Pop" and any("indie pop" in tag for tag in normalized):
        other_pop_tag = any(
            "indie pop" not in tag and any(f" {alias} " in f" {tag} " for alias in aliases)
            for tag in normalized
        )
        return matched and other_pop_tag
    return matched


def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write("\n")
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def build() -> dict[str, Any]:
    tracks = as_map(load_json(VAULT / "tracks.json"))
    artists = as_map(load_json(VAULT / "artists.json"))
    tag_data = load_json(VAULT / "genre_tags.json")
    tags_by_track = tag_data.get("tracks", {})
    if not isinstance(tags_by_track, dict) or not tags_by_track:
        raise RuntimeError("Saved genre_tags.json has no track classifications; refusing to publish empty genre charts.")

    history_path = VAULT / "listening_history.jsonl"
    weekly_plays: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    total_events = 0
    valid_events = 0
    unmatched_tracks = 0
    missing_timestamps = 0
    with history_path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            total_events += 1
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Invalid listening-history JSON on line {line_number}: {exc}") from exc
            track_id = str(event.get("track_id") or "")
            if not track_id or track_id not in tracks:
                unmatched_tracks += 1
                continue
            stamp = timestamp_seconds(event.get("timestamp"))
            if stamp is None:
                missing_timestamps += 1
                continue
            weekly_plays[friday_week_start(stamp)][track_id] += 1
            valid_events += 1

    if not valid_events:
        raise RuntimeError(
            f"No timestamped listening events found ({total_events} total; {missing_timestamps} missing timestamps). "
            "The raw Spotify timestamp fields must be repaired before weekly charts can be generated."
        )

    track_info: dict[str, dict[str, Any]] = {}
    genre_by_track: dict[str, list[str]] = {}
    for track_id in {track_id for week in weekly_plays.values() for track_id in week}:
        track = tracks[track_id]
        artist_id = str(track.get("primary_artist_id") or track.get("artist_id") or "")
        artist = artists.get(artist_id, {})
        artist_name = artist.get("name") or track.get("artist") or track.get("artist_name") or "Unknown Artist"
        title = track.get("title") or track.get("name") or "Unknown Track"
        raw_tags = tags_by_track.get(track_id, [])
        clean_tags = []
        if isinstance(raw_tags, list):
            for tag in raw_tags:
                name = tag.get("name") if isinstance(tag, dict) else tag
                name = str(name or "").strip()
                if name and name.casefold() not in {x.casefold() for x in clean_tags}:
                    clean_tags.append(name)
        track_info[track_id] = {"id": track_id, "title": title, "artist": artist_name}
        genre_by_track[track_id] = clean_tags if 1 <= len(clean_tags) <= 10 else []

    previous_ranks: dict[str, dict[str, int]] = {genre: {} for genre in GENRE_ORDER}
    ever_charted: dict[str, set[str]] = {genre: set() for genre in GENRE_ORDER}
    output_weeks = []
    genre_week_counts = {genre: 0 for genre in GENRE_ORDER}

    for week_start in sorted(weekly_plays):
        plays = weekly_plays[week_start]
        week_charts: dict[str, list[dict[str, Any]]] = {}
        next_previous: dict[str, dict[str, int]] = {genre: {} for genre in GENRE_ORDER}

        for genre in GENRE_ORDER:
            candidates = []
            for track_id, count in plays.items():
                tags = genre_by_track.get(track_id, [])
                if tags and matches_genre(tags, genre):
                    candidates.append({**track_info[track_id], "plays": count})
            candidates.sort(key=lambda row: (-row["plays"], str(row["title"]).casefold(), row["id"]))
            if len(candidates) < MIN_GENRE_SIZE:
                continue

            ranked = candidates[:TOP_N]
            rows = []
            for rank, song in enumerate(ranked, 1):
                track_id = song["id"]
                previous_rank = previous_ranks[genre].get(track_id)
                had_charted = track_id in ever_charted[genre]
                rows.append({
                    **song,
                    "rank": rank,
                    "previousRank": previous_rank,
                    "isNew": not had_charted,
                    "isReEntry": had_charted and previous_rank is None,
                })
                next_previous[genre][track_id] = rank
                ever_charted[genre].add(track_id)
            week_charts[genre] = rows
            genre_week_counts[genre] += 1

        output_weeks.append({
            "start": week_start.isoformat(),
            "end": (date.fromordinal(week_start.toordinal() + 6)).isoformat(),
            "charts": week_charts,
        })
        previous_ranks = next_previous

    if not output_weeks or not any(week["charts"] for week in output_weeks):
        raise RuntimeError("No genre reached the 30-song minimum in any timestamped week; refusing to publish empty charts.")

    payload = {
        "version": 1,
        "source": "Music Vault listening_history.jsonl + genre_tags.json",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "weekStart": "Friday",
        "timezone": "UTC",
        "topN": TOP_N,
        "minimumGenreSongs": MIN_GENRE_SIZE,
        "genreOrder": GENRE_ORDER,
        "stats": {
            "listeningEvents": total_events,
            "timestampedEvents": valid_events,
            "eventsMissingTimestamps": missing_timestamps,
            "eventsWithUnknownTracks": unmatched_tracks,
            "weeks": len(output_weeks),
            "genreWeeks": genre_week_counts,
        },
        "weeks": output_weeks,
    }
    atomic_json(OUTPUT, payload)
    print(json.dumps(payload["stats"], ensure_ascii=False))
    print(f"Wrote {OUTPUT.relative_to(ROOT)} ({OUTPUT.stat().st_size:,} bytes)")
    return payload


if __name__ == "__main__":
    build()
