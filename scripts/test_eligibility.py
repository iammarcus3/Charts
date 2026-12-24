
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_vault


class TestAlbumEligibility(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        self.raw_dir = self.root / "raw" / "listening_history"
        self.vault_dir = self.root / "vault"
        self.reports_dir = self.root / "reports"

        self.raw_dir.mkdir(parents=True)

        # Redirect the real build pipeline to temporary directories.
        self.patcher = patch.multiple(
            build_vault,
            RAW_DIR=self.raw_dir,
            VAULT_DIR=self.vault_dir,
            REPORTS_DIR=self.reports_dir,
            MIN_ALBUM_TRACKS=3,
        )
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temp_dir.cleanup()

    def build_from_scrobbles(self, scrobbles):
        """Write test input and run the actual Vault builder."""
        input_file = self.raw_dir / "test_history.json"
        input_file.write_text(
            json.dumps({"scrobbles": scrobbles}),
            encoding="utf-8",
        )

        manifest = build_vault.build()

        albums = json.loads(
            (self.vault_dir / "albums.json").read_text(
                encoding="utf-8"
            )
        )
        ineligible = json.loads(
            (self.vault_dir / "ineligible_releases.json").read_text(
                encoding="utf-8"
            )
        )
        tracks = json.loads(
            (self.vault_dir / "tracks.json").read_text(
                encoding="utf-8"
            )
        )

        return manifest, albums, ineligible, tracks

    @staticmethod
    def play(artist, album, track, timestamp):
        return {
            "artist": artist,
            "album": album,
            "track": track,
            "timestamp": timestamp,
        }

    def test_single_track_release_is_ineligible(self):
        manifest, albums, ineligible, tracks = (
            self.build_from_scrobbles([
                self.play("Artist", "Single", "Song One", "2026-01-01"),
            ])
        )

        self.assertEqual(len(albums), 0)
        self.assertEqual(len(ineligible), 1)
        self.assertEqual(ineligible[0]["track_count"], 1)
        self.assertEqual(manifest["record_counts"]["tracks"], 1)

    def test_two_track_release_is_ineligible(self):
        _, albums, ineligible, _ = self.build_from_scrobbles([
            self.play("Artist", "Short Release", "Song One", "2026-01-01"),
            self.play("Artist", "Short Release", "Song Two", "2026-01-02"),
        ])

        self.assertEqual(len(albums), 0)
        self.assertEqual(len(ineligible), 1)
        self.assertEqual(ineligible[0]["track_count"], 2)

    def test_three_distinct_tracks_make_release_eligible(self):
        _, albums, ineligible, _ = self.build_from_scrobbles([
            self.play("Artist", "Full Album", "Song One", "2026-01-01"),
            self.play("Artist", "Full Album", "Song Two", "2026-01-02"),
            self.play("Artist", "Full Album", "Song Three", "2026-01-03"),
        ])

        self.assertEqual(len(albums), 1)
        self.assertEqual(len(ineligible), 0)
        self.assertEqual(len(albums[0]["track_ids"]), 3)

    def test_repeated_plays_do_not_inflate_track_count(self):
        _, albums, ineligible, tracks = self.build_from_scrobbles([
            self.play("Artist", "Short Album", "Song One", "2026-01-01"),
            self.play("Artist", "Short Album", "Song One", "2026-01-02"),
            self.play("Artist", "Short Album", "Song Two", "2026-01-03"),
            self.play("Artist", "Short Album", "Song Two", "2026-01-04"),
        ])

        self.assertEqual(len(albums), 0)
        self.assertEqual(len(ineligible), 1)
        self.assertEqual(ineligible[0]["track_count"], 2)
        self.assertEqual(len(tracks), 2)

    def test_scrobble_counts_only_for_its_source_release(self):
        self.build_from_scrobbles([
            self.play("Artist", "Full Album", "Song One", "2026-01-01T10:00:00"),
            self.play("Artist", "Full Album", "Song Two", "2026-01-01T10:01:00"),
            self.play("Artist", "Full Album", "Song Three", "2026-01-01T10:02:00"),
            self.play("Artist", "Separate Single", "Song One", "2026-01-01T10:03:00"),
        ])
        history = [
            json.loads(line)
            for line in (self.vault_dir / "listening_history.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        song_one_events = [event for event in history if event["track_id"] == next(
            track["id"] for track in json.loads((self.vault_dir / "tracks.json").read_text(encoding="utf-8"))
            if track["title"] == "Song One"
        )]
        self.assertEqual(len(song_one_events), 2)
        self.assertTrue(all(event.get("album_id") for event in song_one_events))
        self.assertEqual(len({event["album_id"] for event in song_one_events}), 2)

    def test_same_recording_can_belong_to_multiple_releases(self):
        _, albums, ineligible, tracks = self.build_from_scrobbles([
            self.play("Artist", "Deluxe Album", "Song One", "2026-01-01"),
            self.play("Artist", "Deluxe Album", "Song Two", "2026-01-02"),
            self.play("Artist", "Deluxe Album", "Song Three", "2026-01-03"),
            self.play("Artist", "Single Release", "Song One", "2026-01-04"),
        ])

        eligible_by_title = {
            album["title"]: album for album in albums
        }
        ineligible_by_title = {
            album["title"]: album for album in ineligible
        }

        self.assertIn("Deluxe Album", eligible_by_title)
        self.assertIn("Single Release", ineligible_by_title)
        self.assertEqual(
            ineligible_by_title["Single Release"]["track_count"], 1
        )

        # Song One must be represented by one canonical track ID.
        song_one = [
            track for track in tracks
            if track["title"] == "Song One"
        ]
        self.assertEqual(len(song_one), 1)

        song_one_album_ids = set(song_one[0]["album_ids"])
        self.assertEqual(len(song_one_album_ids), 2)

    def test_accent_and_case_variants_share_canonical_track(self):
        _, _, ineligible, tracks = self.build_from_scrobbles([
            self.play("Beyoncé", "Test Album", "Café Song", "2026-01-01"),
            self.play("beyonce", "Test Album", "Cafe Song", "2026-01-02"),
        ])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(len(ineligible), 1)
        self.assertEqual(ineligible[0]["track_count"], 1)

    def test_distinct_timestamps_preserve_legitimate_plays(self):
        manifest, _, _, _ = self.build_from_scrobbles([
            self.play("Artist", "Album", "Song One", "2026-01-01T10:00:00"),
            self.play("Artist", "Album", "Song One", "2026-01-01T11:00:00"),
        ])

        self.assertEqual(
            manifest["record_counts"]["listening_events"], 2
        )
        self.assertEqual(
            manifest["deduplication"]["duplicate_events_removed"], 0
        )

    def test_exact_duplicate_event_is_removed(self):
        manifest, _, _, _ = self.build_from_scrobbles([
            self.play("Artist", "Album", "Song One", "2026-01-01T10:00:00"),
            self.play("Artist", "Album", "Song One", "2026-01-01T10:00:00"),
        ])

        self.assertEqual(
            manifest["record_counts"]["listening_events"], 1
        )
        self.assertEqual(
            manifest["deduplication"]["duplicate_events_removed"], 1
        )


    def test_lastfm_name_field_is_used_as_track_title(self):
        _, _, _, tracks = self.build_from_scrobbles([
            {
                "artist": {"mbid": "artist-id", "#text": "Aaliyah"},
                "album": {"mbid": "album-id", "#text": "Age Ain't Nothing but a Number"},
                "name": "Back & Forth",
                "date": {"uts": "1760000000", "#text": "Thu, 09 Oct 2025 00:00:00"},
            },
        ])
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Back & Forth")
        self.assertNotEqual(tracks[0]["title"], "Unknown Track")


    def test_unknown_album_placeholder_is_removed_without_losing_play(self):
        manifest, albums, ineligible, tracks = self.build_from_scrobbles([
            self.play("Artist", "Unknown Album", "Song One", "2026-01-01T10:00:00"),
        ])

        self.assertEqual(albums, [])
        self.assertEqual(ineligible, [])
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["album_ids"], [])
        self.assertNotIn("album_id", tracks[0])

        history = [
            json.loads(line)
            for line in (self.vault_dir / "listening_history.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["track_id"], tracks[0]["id"])
        self.assertNotIn("album_id", history[0])
        self.assertEqual(manifest["record_counts"]["listening_events"], 1)



    def test_featured_credit_location_variants_share_one_track(self):
        _, _, _, tracks = self.build_from_scrobbles([
            self.play("Lead Artist feat Guest Artist", "Release A", "Same Song", "2026-01-01T10:00:00"),
            self.play("Lead Artist", "Release B", "Same Song (feat. Guest Artist)", "2026-01-02T10:00:00"),
            self.play("Lead Artist", "Release C", "Same Song featuring Guest Artist", "2026-01-03T10:00:00"),
        ])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Same Song")
        self.assertEqual(len(tracks[0]["credited_artist_ids"]), 2)
        self.assertEqual(len(tracks[0]["album_ids"]), 3)
        self.assertEqual(len(tracks[0]["aliases"]), 2)

    def test_featured_credit_before_version_label_is_normalized(self):
        _, _, _, tracks = self.build_from_scrobbles([
            self.play("Lead Artist", "Release", "Same Song [Radio Edit]", "2026-01-01T10:00:00"),
            self.play("Lead Artist", "Release", "Same Song (feat. Guest Artist) [Radio Edit]", "2026-01-02T10:00:00"),
            self.play("Lead Artist", "Release", "Same Song (with Guest Artist) [Radio Edit]", "2026-01-03T10:00:00"),
        ])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Same Song")
        self.assertIn("Same Song [Radio Edit]", tracks[0]["aliases"])
        self.assertEqual(len(tracks[0]["credited_artist_ids"]), 2)

    def test_redundant_artist_prefix_in_title_is_normalized(self):
        _, _, _, tracks = self.build_from_scrobbles([
            self.play("Banks", "Release", "Warm Water (Snakehips Remix)", "2026-01-01T10:00:00"),
            self.play("Banks", "Release", "Banks - Warm Water (Snakehips Remix)", "2026-01-02T10:00:00"),
        ])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Warm Water")
        self.assertIn("Warm Water (Snakehips Remix)", tracks[0]["aliases"])
        self.assertIn("Banks - Warm Water (Snakehips Remix)", tracks[0]["aliases"])

    def test_co_billed_and_featured_artist_variants_share_canonical_track(self):
        manifest, albums, ineligible, tracks = self.build_from_scrobbles([
            self.play("Jenevieve", "CRYSALIS", "Waiting Room (feat. Jordan Ward)", "2026-03-25T10:00:00"),
            self.play("Jenevieve & Jordan Ward", "Waiting Room Single", "Waiting Room", "2026-03-25T10:01:00"),
            self.play("Jenevieve, Jordan Ward", "Waiting Room - Single", "Waiting Room", "2026-03-25T10:02:00"),
        ])

        waiting_room = [track for track in tracks if track["title"] == "Waiting Room"]
        self.assertEqual(len(waiting_room), 1)
        self.assertEqual(waiting_room[0]["primary_artist_id"], next(
            artist["id"] for artist in json.loads(
                (self.vault_dir / "artists.json").read_text(encoding="utf-8")
            ) if artist["name"] == "Jenevieve"
        ))
        self.assertEqual(len(waiting_room[0]["credited_artist_ids"]), 2)
        self.assertEqual(len(waiting_room[0]["album_ids"]), 3)

        history = [
            json.loads(line)
            for line in (self.vault_dir / "listening_history.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len([event for event in history if event["track_id"] == waiting_room[0]["id"]]), 3)

    def test_joint_artist_credit_is_not_merged_without_featured_credit_evidence(self):
        _, _, _, tracks = self.build_from_scrobbles([
            self.play("Artist One", "Solo Release", "Shared Title", "2026-01-01T10:00:00"),
            self.play("Artist One & Artist Two", "Joint Release", "Shared Title", "2026-01-02T10:00:00"),
        ])
        self.assertEqual(len([track for track in tracks if track["title"] == "Shared Title"]), 2)

    def test_all_bracketed_recording_versions_merge_into_one_canonical_song(self):
        manifest, _, _, tracks = self.build_from_scrobbles([
            self.play("Lead Artist", "Release", "Same Song", "2026-01-01T10:00:00"),
            self.play("Lead Artist", "Release", "Same Song (Radio Edit)", "2026-01-02T10:00:00"),
            self.play("Lead Artist", "Release", "Same Song (Live)", "2026-01-03T10:00:00"),
            self.play("Lead Artist", "Release", "Same Song (Remix)", "2026-01-04T10:00:00"),
            self.play("Lead Artist", "Release", 'Same Song (12" Version)', "2026-01-05T10:00:00"),
            self.play("Lead Artist", "Release", "Same Song [Remastered]", "2026-01-06T10:00:00"),
            self.play("Lead Artist", "Release", "Same Song (Instrumental)", "2026-01-07T10:00:00"),
        ])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Same Song")
        self.assertEqual(len(tracks[0]["source_titles"]), 7)
        history = [
            json.loads(line)
            for line in (self.vault_dir / "listening_history.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(history), 7)
        self.assertEqual(len({event["track_id"] for event in history}), 1)
        audit = json.loads((self.reports_dir / "bracketed_track_title_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(len(audit), 6)
        self.assertTrue(all(row["flagged"] for row in audit))
        self.assertTrue(all(row["resolution"] == "version_or_credit_annotation_normalized_to_canonical_song" for row in audit))
        self.assertEqual(manifest["record_counts"]["bracketed_track_titles_flagged"], 6)

    def test_meaningful_parenthetical_song_title_is_preserved_and_flagged(self):
        manifest, _, _, tracks = self.build_from_scrobbles([
            self.play("Stevie Wonder", "Hotter Than July", "Master Blaster (Jammin')", "2026-01-01T10:00:00"),
        ])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Master Blaster (Jammin')")
        audit = json.loads((self.reports_dir / "bracketed_track_title_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["resolution"], "meaningful_parenthetical_title_retained_for_review")
        self.assertEqual(manifest["record_counts"]["bracketed_track_titles_requiring_manual_review"], 1)

    def test_jointly_billed_artist_names_are_not_guessed_as_featured_credits(self):
        _, _, _, tracks = self.build_from_scrobbles([
            self.play("Artist One & Artist Two", "Release", "Collaboration Song", "2026-01-01T10:00:00"),
            self.play("Artist One", "Release", "Collaboration Song", "2026-01-02T10:00:00"),
        ])

        self.assertEqual(len(tracks), 2)

    def test_45_version_suffix_merges_into_canonical_song_before_album_eligibility(self):
        manifest, albums, ineligible, tracks = self.build_from_scrobbles([
            self.play("Candi Staton", "Young Hearts", "Young Hearts Run Free", "2026-01-01T10:00:00"),
            self.play("Candi Staton", "Young Hearts", "Young Hearts Run Free (45 Version)", "2026-01-02T10:00:00"),
            self.play("Candi Staton", "Young Hearts", "Song Two", "2026-01-03T10:00:00"),
            self.play("Candi Staton", "Young Hearts", "Song Three", "2026-01-04T10:00:00"),
        ])

        self.assertEqual(len(tracks), 3)
        canonical = next(track for track in tracks if track["title"] == "Young Hearts Run Free")
        self.assertIn("Young Hearts Run Free (45 Version)", canonical["aliases"])
        self.assertEqual(len(albums), 1)
        self.assertEqual(ineligible, [])
        self.assertEqual(len(albums[0]["track_ids"]), 3)
        self.assertIn(canonical["id"], albums[0]["track_ids"])

        history = [
            json.loads(line)
            for line in (self.vault_dir / "listening_history.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        merged_events = [event for event in history if event["track_id"] == canonical["id"]]
        self.assertEqual(len(merged_events), 2)
        self.assertNotIn("FUZZY_AUTO_MERGE_THRESHOLD", manifest["settings"])
        self.assertIsNone(manifest["deduplication"]["track_similarity_auto_merge_threshold"])
        self.assertEqual(manifest["deduplication"]["fuzzy_metadata_matches_auto_merged"], 0)

    def test_similar_but_different_titles_are_reviewed_not_automatically_merged(self):
        manifest, _, _, tracks = self.build_from_scrobbles([
            self.play("Artist", "Release", "American Life", "2026-01-01T10:00:00"),
            self.play("Artist", "Release", "American Pie", "2026-01-02T10:00:00"),
        ])

        self.assertEqual(len(tracks), 2)
        self.assertEqual(manifest["deduplication"]["fuzzy_metadata_matches_auto_merged"], 0)
        self.assertGreaterEqual(manifest["record_counts"]["fuzzy_candidates_for_review"], 1)

    def test_single_version_suffix_shares_original_song_identity(self):
        manifest, _, _, tracks = self.build_from_scrobbles([
            self.play("Michael Jackson", "Off the Wall", "Rock with You", "2026-01-01T10:00:00"),
            self.play("Michael Jackson", "The Essential Michael Jackson", "Rock With You (single version)", "2026-01-02T10:00:00"),
            self.play("Michael Jackson", "The Essential Michael Jackson", "Rock With You - Single Version", "2026-01-03T10:00:00"),
        ])

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["title"], "Rock with You")
        self.assertIn("Rock With You (single version)", tracks[0]["aliases"])
        self.assertIn("Rock With You - Single Version", tracks[0]["aliases"])
        history = [
            json.loads(line)
            for line in (self.vault_dir / "listening_history.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(history), 3)
        self.assertEqual(len({event["track_id"] for event in history}), 1)
        self.assertEqual(len(tracks[0]["album_ids"]), 2)
        self.assertEqual(manifest["deduplication"]["fuzzy_metadata_matches_auto_merged"], 0)


    def test_approved_dont_remind_me_artist_credit_variants_merge_safely(self):
        manifest, _, _, tracks = self.build_from_scrobbles([
            self.play("Amber Mark & Anderson .Paak", "Release A", "Don't Remind Me", "2026-07-10T10:00:00"),
            self.play("Amber Mark, Anderson .Paak", "Release B", "Don't Remind Me", "2026-10-02T10:00:00"),
            self.play("Amber Mark", "Release C", "Don't Remind Me", "2026-08-07T10:00:00"),
        ])

        self.assertEqual(len(tracks), 1)
        canonical = tracks[0]
        self.assertEqual(canonical["title"], "Don't Remind Me")
        self.assertEqual(canonical["primary_artist_id"], next(
            artist["id"] for artist in json.loads(
                (self.vault_dir / "artists.json").read_text(encoding="utf-8")
            ) if artist["name"] == "Amber Mark & Anderson .Paak"
        ))
        self.assertEqual(len(canonical["credited_artist_ids"]), 2)
        self.assertEqual(len(canonical["album_ids"]), 3)

        history = [
            json.loads(line)
            for line in (self.vault_dir / "listening_history.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(history), 3)
        self.assertEqual({event["track_id"] for event in history}, {canonical["id"]})
        self.assertEqual(manifest["record_counts"]["tracks"], 1)


if __name__ == "__main__":
    unittest.main()
