"""Build compact inputs for the Label & Artist Financial Review.

A song is NEW in the year it first enters the weekly Hot100 Top 100 (2018–2026).
This modelled debut year is not an external release date or first-listening year.
"""
from __future__ import annotations
import json
import hashlib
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

    # Atlantic restructuring effective 2023: buyers assume the stated share of
    # Atlantic's debt and receive the same share of its artist roster.
    acquisition_shares = [("Sony", .30), ("Republic", .20), ("Parkwood", .10),
                          ("Columbia", .20), ("Epic", .05)]
    atlantic_ids = sorted(aid for aid, label in artist_labels.items() if label == "Atlantic")
    total = len(atlantic_ids)
    boundaries = []
    cumulative = 0
    for label, share in acquisition_shares:
        cumulative += share
        boundaries.append((label, round(total * cumulative)))
    atlantic_successors = {}
    start = 0
    for label, stop in boundaries:
        for aid in atlantic_ids[start:stop]:
            atlantic_successors[aid] = label
        start = stop
    # Remaining 15% stay with Atlantic.
    def artist_label_by_year(aid, original, year):
        return (atlantic_successors.get(str(aid), "Atlantic")
                if original == "Atlantic" and year >= 2023 else original)

    meta = {}
    for tid, track in tracks.items():
        ids = track.get("credited_artist_ids") or track.get("artist_ids") or []
        if not isinstance(ids, list):
            ids = [ids]
        ids = [x.get("id") or x.get("artist_id") or x.get("artistId") if isinstance(x, dict) else x for x in ids]
        primary = track.get("primary_artist_id")
        ids = list(dict.fromkeys(str(x) for x in ids if x))
        if primary:
            primary = str(primary)
            ids = [primary] + [x for x in ids if x != primary]
        lead = artists.get(ids[0], {}) if ids else {}
        label = artist_labels.get(ids[0]) if ids else None
        if not label:
            raw_label = str(lead.get("label") or lead.get("record_label") or lead.get("label_name") or lead.get("recordLabel") or "").strip()
            label = next((name for name in ("Columbia","Republic","Sony","Parkwood","Epic","Atlantic") if name.casefold() == raw_label.casefold()), None)
        meta[tid] = {"artist_ids": ids, "label": label,
                     "label_by_year": {str(y): artist_label_by_year(ids[0], label, y) for y in range(2018, 2027)} if ids else {}}
    annual = defaultdict(int)
    weekly = defaultdict(int)
    annual_album = defaultdict(int)
    weekly_album = defaultdict(int)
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
            chart_year = datetime.fromordinal(friday).year
            weekly[(chart_year, week_start, tid)] += 1
            raw_album = event.get("album_id")
            aid = str(raw_album.get("id") or raw_album.get("album_id")) if isinstance(raw_album, dict) else str(raw_album or "")
            if aid and aid in albums:
                annual_album[(dt.year, aid)] += 1
                weekly_album[(dt.year, week_start, aid)] += 1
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

    # Every catalogued song with a known label must incur exactly one new-song
    # fee. If it never enters the Hot100 Top 100, assign a stable pseudo-random
    # billing year in 2018–2026. Hashing the track ID keeps the year unchanged
    # across rebuilds, so fees never jump between years or duplicate.
    fallback_billing = defaultdict(int)
    for tid, track in meta.items():
        if track.get("label") not in { "Columbia", "Republic", "Sony", "Parkwood", "Epic", "Atlantic" }:
            continue
        if "hot100_debut_year" not in track:
            digest = hashlib.sha256(str(tid).encode("utf-8")).digest()
            year = 2018 + (int.from_bytes(digest[:4], "big") % 9)
            track["hot100_debut_year"] = year
            track["debut_year_fallback"] = True
            fallback_billing[year] += 1


    # Album units follow the main chart's official debut and ranking rules.
    def points_for_rank(rank):
        if rank == 1: return 100
        if rank == 2: return 98
        return max(1, int(98 - ((rank - 2) * 97 / 98) + 0.5))

    album_track_sets = {aid: set(str(x) for x in album.get("track_ids", []) if str(x) in tracks)
                        for aid, album in albums.items()}
    for tid, track in tracks.items():
        rels = track.get("album_ids") or ([track.get("album_id")] if track.get("album_id") else [])
        for aid in rels:
            if str(aid) in album_track_sets:
                album_track_sets[str(aid)].add(tid)
    eligible = {aid for aid, ids in album_track_sets.items() if len(ids) >= 3}
    song_week = defaultdict(list)
    for (year, week, tid), plays in weekly.items():
        song_week[(year, week)].append((tid, plays))
    debuted = set()
    album_points = defaultdict(int)
    album_base_units = defaultdict(int)
    album_meta = {}
    for aid, album in albums.items():
        lead = str(album.get("primary_artist_id") or album.get("artist_id") or "")
        original_label = artist_labels.get(lead)
        album_meta[aid] = {"artist_id": lead, "label": original_label,
                           "label_by_year": {str(y): artist_label_by_year(lead, original_label, y) for y in range(2018, 2027)},
                           "title": album.get("title") or "Unknown Album"}
    for key in sorted(set(song_week) | {(y, w) for y, w, _ in weekly_album}):
        hot100 = sorted(song_week.get(key, []), key=lambda x: (-x[1], x[0]))[:100]
        qualifying = defaultdict(set)
        for tid, _ in hot100:
            track = tracks.get(tid, {})
            rels = track.get("album_ids") or ([track.get("album_id")] if track.get("album_id") else [])
            for aid in rels:
                aid = str(aid)
                if aid in eligible:
                    qualifying[aid].add(tid)
        for aid, ids in qualifying.items():
            if len(ids) >= 3:
                debuted.add(aid)
        rows = [(aid, plays) for (y, w, aid), plays in weekly_album.items()
                if (y, w) == key and aid in debuted]
        for aid, plays in rows:
            album_base_units[(key[0], aid)] += plays * 5000
        rows.sort(key=lambda x: (-x[1], x[0]))
        for rank, (aid, _plays) in enumerate(rows[:100], 1):
            album_points[(key[0], aid)] += points_for_rank(rank) * 500
    annual_album_units = {}
    first_debut = {}
    for (year, week), rows in song_week.items():
        hot100 = sorted(rows, key=lambda x: (-x[1], x[0]))[:100]
        qualifying = defaultdict(set)
        for tid, _ in hot100:
            track = tracks.get(tid, {})
            rels = track.get("album_ids") or ([track.get("album_id")] if track.get("album_id") else [])
            for aid in rels:
                if str(aid) in eligible:
                    qualifying[str(aid)].add(tid)
        for aid, ids in qualifying.items():
            if len(ids) >= 3:
                first_debut.setdefault(aid, year)
    for key, base_units in album_base_units.items():
        annual_album_units[key] = base_units + album_points[key]

    # The browser only needs each week's ranked Hot100 Top 100 for song
    # rank points, chart-entry fees, and NEW-debut checks. Keep full weekly
    # aggregates above for accurate album/debut calculations, but publish
    # only Top 100 rows to avoid shipping a huge redundant payload to phones.
    weekly_top100 = []
    weekly_groups = defaultdict(list)
    for (year, week, tid), plays in weekly.items():
        weekly_groups[(year, week)].append((tid, plays))
    for (year, week), rows in sorted(weekly_groups.items()):
        rows.sort(key=lambda item: (-item[1], item[0]))
        weekly_top100.extend(
            {"year": year, "week": week, "track_id": tid, "plays": plays}
            for tid, plays in rows[:100]
        )

    OUT.write_text(json.dumps({
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_events": valid,
        "track_meta": meta,
        "album_meta": album_meta,
        "annual_album_units": [{"year": y, "album_id": aid, "units": units} for (y, aid), units in annual_album_units.items()],
        "artist_meta": {aid: {"name": a.get("name") or "Unknown artist",
                              "label": artist_labels.get(aid) or next((n for n in ("Columbia","Republic","Sony","Parkwood","Epic","Atlantic") if n.casefold() == str(a.get("label") or a.get("record_label") or a.get("label_name") or a.get("recordLabel") or "").strip().casefold()), None),
                              "label_by_year": {str(y): artist_label_by_year(aid, artist_labels.get(aid) or next((n for n in ("Columbia","Republic","Sony","Parkwood","Epic","Atlantic") if n.casefold() == str(a.get("label") or a.get("record_label") or a.get("label_name") or a.get("recordLabel") or "").strip().casefold()), None), y) for y in range(2018, 2027)}} for aid, a in artists.items()},
        "annual_track_plays": [{"year": y, "track_id": tid, "plays": count} for (y, tid), count in annual.items()],
        "weekly_track_plays": weekly_top100
    }, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Built {OUT}: {valid:,} source events -> {len(annual):,} annual track rows and {len(weekly):,} weekly track rows; fallback billing years assigned to {sum(fallback_billing.values()):,} labelled tracks without a Hot100 debut")

if __name__ == "__main__":
    main()

# Refresh trigger: compact Label Review data builder is wired into its own workflow.
