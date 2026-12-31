import csv
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

import sync  # noqa: E402


class TestSteamBacklogSync(unittest.TestCase):
    def test_backloggd_url_encodes_spaces_and_punctuation(self):
        url = sync.build_backloggd_url("Baldur's Gate 3: Deluxe")
        self.assertEqual(
            url,
            "https://backloggd.com/search/games/Baldur%27s%20Gate%203%3A%20Deluxe",
        )

    def test_suggest_status_rules(self):
        now = time.time()
        self.assertEqual(sync.suggest_status(0, None, None, None, now), "Unplayed")
        self.assertEqual(sync.suggest_status(120, int(now - 5 * 86400), 20.0, 10, now), "Playing")
        self.assertEqual(sync.suggest_status(120, int(now - 60 * 86400), 20.0, 10, now), "Paused")
        self.assertEqual(sync.suggest_status(600, int(now - 90 * 86400), 100.0, 20, now), "Completed")

    def test_merge_preserves_user_overrides(self):
        now = time.time()
        steam_games = [
            {
                "appid": 1145360,
                "name": "Hades",
                "playtime_forever": 600,
                "playtime_2weeks": 120,
                "rtime_last_played": int(now - 2 * 86400),
            },
            {
                "appid": 1091500,
                "name": "Cyberpunk 2077",
                "playtime_forever": 0,
                "rtime_last_played": 0,
            },
        ]
        overrides = {
            1145360: {
                "name": "Hades",
                "status": "Paused",
                "priority": "High",
                "rating": "9.5",
                "notes": "Taking a short break.",
            }
        }
        merged = sync.merge_library(
            steam_games=steam_games,
            overrides=overrides,
            achievements_by_appid={1145360: {"unlocked": 20, "total": 40, "percent": 50.0}},
            previous_by_appid={},
            now_ts=now,
        )
        by_id = {g["appid"]: g for g in merged}
        self.assertEqual(by_id[1145360]["suggested_status"], "Playing")
        self.assertEqual(by_id[1145360]["custom_status"], "Paused")
        self.assertEqual(by_id[1145360]["status"], "Paused")
        self.assertEqual(by_id[1145360]["priority"], "High")
        self.assertEqual(by_id[1145360]["rating"], "9.5")
        self.assertEqual(by_id[1145360]["notes"], "Taking a short break.")
        self.assertEqual(by_id[1091500]["status"], "Unplayed")

    def test_compute_changes_resets_baseline_for_sample_data(self):
        previous = {"generated_at": "2026-12-28T06:00:00Z", "is_sample_data": True, "games": []}
        diff = sync.compute_changes([], previous, "2026-12-30T00:00:00Z")
        self.assertTrue(diff["baseline_reset"])
        self.assertEqual(diff["summary"]["total_changed_count"], 0)

    def test_compute_changes_detects_new_playtime_and_achievements(self):
        previous = {
            "generated_at": "2026-12-20T00:00:00Z",
            "is_sample_data": False,
            "games": [
                {
                    "appid": 1,
                    "name": "Alpha",
                    "playtime_minutes": 100,
                    "achievements": {"unlocked": 2, "total": 10, "percent": 20.0},
                },
                {
                    "appid": 2,
                    "name": "Beta",
                    "playtime_minutes": 50,
                    "achievements": None,
                },
            ],
        }
        current = [
            {
                "appid": 1,
                "name": "Alpha",
                "playtime_minutes": 160,
                "suggested_status": "Playing",
                "status": "Playing",
                "achievements": {"unlocked": 5, "total": 10, "percent": 50.0},
            },
            {
                "appid": 2,
                "name": "Beta",
                "playtime_minutes": 50,
                "suggested_status": "Paused",
                "status": "Paused",
                "achievements": None,
            },
            {
                "appid": 3,
                "name": "Gamma",
                "playtime_minutes": 0,
                "suggested_status": "Unplayed",
                "status": "Unplayed",
                "achievements": None,
            },
        ]
        diff = sync.compute_changes(current, previous, "2026-12-27T00:00:00Z")
        self.assertFalse(diff["baseline_reset"])
        self.assertEqual(diff["summary"]["new_games_count"], 1)
        self.assertEqual(diff["summary"]["playtime_changed_count"], 1)
        self.assertEqual(diff["summary"]["achievement_changed_count"], 1)
        self.assertEqual(diff["summary"]["total_playtime_delta_minutes"], 60)
        self.assertEqual(diff["changed_appids"], [1, 3])

    def test_end_to_end_sync_does_not_overwrite_user_overrides_and_mirrors_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data_dir = tmp_path / "data"
            docs_data_dir = tmp_path / "docs" / "data"
            data_dir.mkdir(parents=True)

            overrides_path = data_dir / "user_overrides.csv"
            original_overrides = (
                "appid,name,status,priority,rating,notes\n"
                "620,Portal 2,Completed,Low,10,Classic co-op.\n"
            )
            overrides_path.write_text(original_overrides, encoding="utf-8")

            fake_games = [
                {
                    "appid": 620,
                    "name": "Portal 2",
                    "playtime_forever": 900,
                    "rtime_last_played": int(time.time() - 86400),
                }
            ]
            with mock.patch.object(sync, "fetch_owned_games", return_value=fake_games):
                sync.sync(
                    api_key="dummy-key",
                    steam_id="76561198000000000",
                    data_dir=data_dir,
                    docs_data_dir=docs_data_dir,
                )

            # Overrides file must be untouched.
            self.assertEqual(overrides_path.read_text(encoding="utf-8"), original_overrides)

            # All outputs exist and mirror matches.
            self.assertTrue((data_dir / "library.json").exists())
            self.assertTrue((data_dir / "changes.json").exists())
            self.assertTrue((data_dir / "library.csv").exists())
            self.assertEqual(
                (data_dir / "library.json").read_text(encoding="utf-8"),
                (docs_data_dir / "library.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                (data_dir / "changes.json").read_text(encoding="utf-8"),
                (docs_data_dir / "changes.json").read_text(encoding="utf-8"),
            )

            lib = json.loads((data_dir / "library.json").read_text(encoding="utf-8"))
            self.assertEqual(lib["games"][0]["status"], "Completed")
            self.assertEqual(lib["games"][0]["notes"], "Classic co-op.")

            with (data_dir / "library.csv").open("r", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "Portal 2")
            self.assertEqual(rows[0]["backloggd_url"], "https://backloggd.com/search/games/Portal%202")


if __name__ == "__main__":
    unittest.main()
