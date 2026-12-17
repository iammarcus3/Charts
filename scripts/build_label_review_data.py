"""Build compact inputs for the Label & Artist Financial Review.

A song is NEW in the year it first enters the weekly Hot100 Top 100 (2018–2026).
This modelled debut year is not an external release date or first-listening year.
"""
from __future__ import annotations
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

VAULT = Path("vault")
OUT = VAULT / "label-review-data.json"
LABELS = {"columbia", "republic", "sony", "parkwood", "epic", "atlantic"}

def load_map(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else list(data.values())
    return {str(x["id"]): x for x in rows if isinstance(x, dict) and x.get("id") is not None}

def timestamp(value):
    if isinstance(value, dict):
        value = value.get("uts") or value.get("timestamp") or value.get("played_at") or value.get("date") or value.get("datetime") or value.get("#text")
    if value is None or value == "":
        return None
    try:
        n = float(value)
        if n > 1e12:
            n /= 1000
        return datetime.fromtimestamp(n, timezone.utc)
    except (ValueError, TypeError, OSError, OverflowError):
        try:
            text = str(value).replace("Z", "+00:00")
            d = datetime.fromisoformat(text)
            return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
        except ValueError:
            return None

def release_year(track, albums):
    """Resolve original release year from track metadata or linked album metadata."""
    candidates = [
        track.get("release_date"), track.get("releaseDate"),
        track.get("first_release_date"), track.get("firstReleaseDate"),
        track.get("release_year"),
    ]
    album_ids = track.get("album_ids") or ([track.get("album_id")] if track.get("album_id") else [])
    for album_id in album_ids:
        album = albums.get(str(album_id), {})
        candidates.extend([
            album.get("release_date"), album.get("releaseDate"),
            album.get("first_release_date"), album.get("firstReleaseDate"),
            album.get("release_year"),
        ])
    for value in candidates:
        if isinstance(value, dict):
            value = value.get("#text") or value.get("#TEXT") or value.get("date") or value.get("value") or value.get("timestamp")
        if value is None or value == "":
            continue
        text = str(value).strip()
        if len(text) == 4 and text.isdigit():
            year = int(text)
            if 1800 <= year <= 2200:
                return year
        parsed = timestamp(value)
        if parsed:
            return parsed.year
    return None


def main():
    tracks = load_map(VAULT / "tracks.json")
    albums = load_map(VAULT / "albums.json")
    artists = load_map(VAULT / "artists.json")
    # Artist labels live in the central assignment file, not artists.json.
    # Keep that source of truth intact and apply it to every track's lead artist.
    label_source = json.loads((VAULT / "artist_labels.json").read_text(encoding="utf-8"))
    artist_labels = {
        str(row["id"]): str(row["record_label"])
        for row in label_source.get("artists", [])
        if row.get("id") and row.get("record_label") in {"Columbia", "Republic", "Sony", "Parkwood", "Epic", "Atlantic"}
    }
    meta = {}
    for tid, track in tracks.items():
        ids = track.get("credited_artist_ids") or track.get("artist_ids") or []
        if not isinstance(ids, list):
            ids = [ids]
        ids = [x.get("id") or x.get("artist_id") or x.get("artistId") if isinstance(x, dict) else x for x in ids]
        primary = track.get("primary_artist_id")
        if primary and primary not in ids:
            ids.insert(0, primary)
        ids = list(dict.fromkeys(str(x) for x in ids if x))
        lead = artists.get(ids[0], {}) if ids else {}
        label = artist_labels.get(ids[0]) if ids else None
        if not label:
            raw_label = str(lead.get("label") or lead.get("record_label") or lead.get("label_name") or lead.get("recordLabel") or "").strip()
            label = next((name for name in ("Columbia","Republic","Sony","Parkwood","Epic","Atlantic") if name.casefold() == raw_label.casefold()), None)
        year = release_year(track, albums)
        release_date = track.get("release_date") or track.get("releaseDate") or track.get("first_release_date")
        if not release_date:
            for album_id in (track.get("album_ids") or [track.get("album_id")]):
                album = albums.get(str(album_id), {})
                release_date = album.get("release_date") or album.get("releaseDate") or album.get("first_release_date")
                if release_date:
                    break
        meta[tid] = {"artist_ids": ids, "label": label}
    annual = defaultdict(int)
    weekly = defaultdict(int)
    history = VAULT / "listening_history.jsonl"
    valid = 0
    with history.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            raw_id = event.get("track_id") or event.get("trackId") or event.get("track")
            tid = str(raw_id.get("id") or raw_id.get("track_id")) if isinstance(raw_id, dict) else str(raw_id or "")
            dt = timestamp(event.get("timestamp") or event.get("uts") or event.get("played_at") or event.get("date") or event.get("datetime"))
            if not tid or tid not in meta or dt is None or not 2018 <= dt.year <= 2026:
                continue
            annual[(dt.year, tid)] += 1
            # Friday-to-Thursday chart week, anchored to Friday UTC.
            days_since_friday = (dt.weekday() - 4) % 7
            friday = (dt.date()).toordinal() - days_since_friday
            week_start = datetime.fromordinal(friday).date().isoformat()
            weekly[(dt.year, week_start, tid)] += 1
            valid += 1
    # Determine each track's first NEW Hot100 appearance. Earlier listening does not
    # create a debut; later chart weeks never create another release fee.
    chart_weeks = defaultdict(list)
    for (year, week, tid), plays in weekly.items():
        chart_weeks[(week, year)].append((tid, plays))
    debut_year = {}
    for (week, year), rows in sorted(chart_weeks.items()):
        ranked = sorted(rows, key=lambda item: (-item[1], item[0]))[:100]
        for tid, _plays in ranked:
            debut_year.setdefault(tid, year)
    for tid, year in debut_year.items():
        if tid in meta:
            meta[tid]["hot100_debut_year"] = year

    OUT.write_text(json.dumps({
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_events": valid,
        "track_meta": meta,
        "artist_meta": {aid: {"name": a.get("name") or "Unknown artist", "label": artist_labels.get(aid) or next((n for n in ("Columbia","Republic","Sony","Parkwood","Epic","Atlantic") if n.casefold() == str(a.get("label") or a.get("record_label") or a.get("label_name") or a.get("recordLabel") or "").strip().casefold()), None)} for aid, a in artists.items()},
        "annual_track_plays": [{"year": y, "track_id": tid, "plays": count} for (y, tid), count in annual.items()],
        "weekly_track_plays": [{"year": y, "week": w, "track_id": tid, "plays": count} for (y, w, tid), count in weekly.items()]
    }, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Built {OUT}: {valid:,} source events -> {len(annual):,} annual track rows and {len(weekly):,} weekly track rows")

if __name__ == "__main__":
    main()

# Refresh trigger: compact Label Review data builder is wired into its own workflow.
