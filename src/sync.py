#!/usr/bin/env python3
"""Sync an owned Steam library using only the official Steam Web API.

Environment variables:
    STEAM_API_KEY            Required. Your Steam Web API key.
    STEAM_ID                 Required. Your 64-bit SteamID (SteamID64).
    SYNC_ACHIEVEMENTS        Optional. "true" to fetch achievement progress (default: "false").
    PLAYING_DAYS_THRESHOLD   Optional. Days since last play to suggest "Playing" (default: 30).
    MAX_ACHIEVEMENT_REQUESTS Optional. Max achievement API calls per run (default: 250).
    REQUEST_DELAY_SECONDS    Optional. Delay between achievement API calls (default: 0.2).

Files read (never overwritten once present):
    data/user_overrides.csv  User-managed status, priority, rating, and personal notes.

Files written:
    data/library.json        Full merged library snapshot.
    data/changes.json        Diff compared to the previous library snapshot.
    data/library.csv         Spreadsheet-friendly export of the merged library.
    docs/data/library.json   Mirror for GitHub Pages (served from docs/).
    docs/data/changes.json   Mirror for GitHub Pages (served from docs/).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

STEAM_API_BASE = "https://api.steampowered.com"
OWNED_GAMES_URL = f"{STEAM_API_BASE}/IPlayerService/GetOwnedGames/v1/"
ACHIEVEMENTS_URL = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v1/"

USER_OVERRIDE_FIELDS = ["appid", "name", "status", "priority", "rating", "notes"]
LIBRARY_CSV_FIELDS = [
    "appid",
    "name",
    "status",
    "suggested_status",
    "custom_status",
    "priority",
    "rating",
    "playtime_minutes",
    "playtime_hours",
    "playtime_2weeks_minutes",
    "last_played_at",
    "achievements_unlocked",
    "achievements_total",
    "achievement_percent",
    "notes",
    "steam_url",
    "backloggd_url",
]

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = REPO_ROOT / "data"
DEFAULT_DOCS_DATA_DIR = REPO_ROOT / "docs" / "data"


def parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def timestamp_to_iso(unix_ts: int | None) -> str | None:
    if not unix_ts or unix_ts <= 0:
        return None
    return datetime.fromtimestamp(unix_ts, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_steam_url(appid: int) -> str:
    return f"https://store.steampowered.com/app/{appid}"


def build_backloggd_url(name: str) -> str:
    return f"https://backloggd.com/search/games/{quote(name.strip(), safe='')}"


def http_get_json(url: str, params: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    query = urlencode(params)
    request = Request(f"{url}?{query}", headers={"User-Agent": "unbooted/1.0"})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_owned_games(api_key: str, steam_id: str) -> list[dict[str, Any]]:
    """Fetch owned games from Steam's official IPlayerService/GetOwnedGames/v1 endpoint."""
    payload = http_get_json(
        OWNED_GAMES_URL,
        {
            "key": api_key,
            "steamid": steam_id,
            "include_appinfo": 1,
            "include_played_free_games": 1,
            "format": "json",
        },
    )
    response = payload.get("response", {})
    games = response.get("games")
    if games is None:
        raise RuntimeError(
            "Steam returned no games list. Make sure your Steam profile's "
            "'Game details' privacy setting is set to Public."
        )
    return games


def fetch_game_achievements(
    api_key: str,
    steam_id: str,
    appid: int,
) -> dict[str, Any] | None:
    """Fetch achievement counts for one game.

    Returns None when the game has no achievements or Steam declines the request.
    """
    try:
        payload = http_get_json(
            ACHIEVEMENTS_URL,
            {
                "key": api_key,
                "steamid": steam_id,
                "appid": appid,
                "format": "json",
            },
            timeout=15,
        )
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError):
        return None

    stats = payload.get("playerstats", {})
    if not stats.get("success"):
        return None
    achievements = stats.get("achievements")
    if not achievements:
        return None

    total = len(achievements)
    unlocked = sum(1 for item in achievements if int(item.get("achieved", 0)) == 1)
    percent = round((unlocked / total) * 100, 1) if total > 0 else 0.0
    return {
        "unlocked": unlocked,
        "total": total,
        "percent": percent,
    }


def ensure_overrides_file(path: Path) -> None:
    """Create data/user_overrides.csv with headers if it does not exist yet."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=USER_OVERRIDE_FIELDS)
        writer.writeheader()


def load_user_overrides(path: Path) -> dict[int, dict[str, str]]:
    """Load user-edited overrides keyed by appid. Never modifies existing rows."""
    if not path.exists():
        return {}
    overrides: dict[int, dict[str, str]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            raw_appid = (row.get("appid") or "").strip()
            if not raw_appid or not raw_appid.isdigit():
                continue
            appid = int(raw_appid)
            overrides[appid] = {
                "name": (row.get("name") or "").strip(),
                "status": (row.get("status") or "").strip(),
                "priority": (row.get("priority") or "").strip(),
                "rating": (row.get("rating") or "").strip(),
                "notes": (row.get("notes") or "").strip(),
            }
    return overrides


def load_previous_library(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None


def suggest_status(
    playtime_minutes: int,
    last_played_ts: int | None,
    achievement_percent: float | None,
    achievement_total: int | None,
    now_ts: float,
    playing_days_threshold: int = 30,
) -> str:
    """Return an automatic status suggestion that users can override."""
    if achievement_total and achievement_total > 0 and achievement_percent is not None:
        if achievement_percent >= 100.0:
            return "Completed"
    if playtime_minutes <= 0:
        return "Unplayed"
    if last_played_ts and last_played_ts > 0:
        age_days = (now_ts - last_played_ts) / 86400.0
        if age_days <= playing_days_threshold:
            return "Playing"
    return "Paused"


def merge_library(
    steam_games: list[dict[str, Any]],
    overrides: dict[int, dict[str, str]],
    achievements_by_appid: dict[int, dict[str, Any] | None],
    previous_by_appid: dict[int, dict[str, Any]],
    now_ts: float,
    playing_days_threshold: int = 30,
) -> list[dict[str, Any]]:
    """Merge Steam API records, optional achievements, and user overrides."""
    merged: list[dict[str, Any]] = []

    for raw in steam_games:
        appid = int(raw["appid"])
        override = overrides.get(appid, {})
        previous = previous_by_appid.get(appid, {})

        name = (raw.get("name") or override.get("name") or f"App {appid}").strip()
        playtime_minutes = int(raw.get("playtime_forever") or 0)
        playtime_2weeks_minutes = int(raw.get("playtime_2weeks") or 0)
        raw_last_played = int(raw.get("rtime_last_played") or 0)
        last_played_ts = raw_last_played if raw_last_played > 0 else None

        # Use fresh achievements when fetched; otherwise carry over previous values.
        if appid in achievements_by_appid:
            ach = achievements_by_appid[appid]
        elif previous.get("achievements"):
            ach = previous["achievements"]
        else:
            ach = None

        ach_unlocked = ach["unlocked"] if ach else None
        ach_total = ach["total"] if ach else None
        ach_percent = ach["percent"] if ach else None

        suggested = suggest_status(
            playtime_minutes=playtime_minutes,
            last_played_ts=last_played_ts,
            achievement_percent=ach_percent,
            achievement_total=ach_total,
            now_ts=now_ts,
            playing_days_threshold=playing_days_threshold,
        )

        custom_status = override.get("status", "")
        effective_status = custom_status or suggested

        merged.append(
            {
                "appid": appid,
                "name": name,
                "playtime_minutes": playtime_minutes,
                "playtime_hours": round(playtime_minutes / 60.0, 1),
                "playtime_2weeks_minutes": playtime_2weeks_minutes,
                "last_played_ts": last_played_ts,
                "last_played_at": timestamp_to_iso(last_played_ts),
                "suggested_status": suggested,
                "custom_status": custom_status,
                "status": effective_status,
                "priority": override.get("priority", ""),
                "rating": override.get("rating", ""),
                "notes": override.get("notes", ""),
                "achievements": ach,
                "steam_url": build_steam_url(appid),
                "backloggd_url": build_backloggd_url(name),
            }
        )

    merged.sort(key=lambda g: (-(g["last_played_ts"] or 0), -g["playtime_minutes"], g["name"].lower()))
    return merged


def compute_changes(
    current_games: list[dict[str, Any]],
    previous_library: dict[str, Any] | None,
    generated_at: str,
) -> dict[str, Any]:
    """Compute new games, playtime deltas, and achievement deltas."""
    is_baseline = previous_library is None or bool(previous_library.get("is_sample_data"))
    if is_baseline:
        return {
            "generated_at": generated_at,
            "previous_sync_at": None,
            "baseline_reset": True,
            "summary": {
                "new_games_count": 0,
                "playtime_changed_count": 0,
                "achievement_changed_count": 0,
                "total_changed_count": 0,
                "total_playtime_delta_minutes": 0,
            },
            "new_games": [],
            "playtime_changes": [],
            "achievement_changes": [],
            "changed_appids": [],
        }

    previous_games = {int(g["appid"]): g for g in previous_library.get("games", [])}
    new_games: list[dict[str, Any]] = []
    playtime_changes: list[dict[str, Any]] = []
    achievement_changes: list[dict[str, Any]] = []
    changed_appids: set[int] = set()

    for game in current_games:
        appid = game["appid"]
        prev = previous_games.get(appid)
        if prev is None:
            new_games.append(
                {
                    "appid": appid,
                    "name": game["name"],
                    "playtime_minutes": game["playtime_minutes"],
                    "suggested_status": game["suggested_status"],
                    "status": game["status"],
                }
            )
            changed_appids.add(appid)
            continue

        prev_minutes = int(prev.get("playtime_minutes") or 0)
        curr_minutes = int(game["playtime_minutes"])
        if curr_minutes != prev_minutes:
            delta = curr_minutes - prev_minutes
            playtime_changes.append(
                {
                    "appid": appid,
                    "name": game["name"],
                    "previous_minutes": prev_minutes,
                    "current_minutes": curr_minutes,
                    "delta_minutes": delta,
                }
            )
            changed_appids.add(appid)

        curr_ach = game.get("achievements")
        prev_ach = prev.get("achievements")
        if curr_ach and prev_ach:
            prev_unlocked = int(prev_ach.get("unlocked") or 0)
            curr_unlocked = int(curr_ach.get("unlocked") or 0)
            if curr_unlocked != prev_unlocked:
                achievement_changes.append(
                    {
                        "appid": appid,
                        "name": game["name"],
                        "previous_unlocked": prev_unlocked,
                        "current_unlocked": curr_unlocked,
                        "total": int(curr_ach.get("total") or 0),
                        "delta_unlocked": curr_unlocked - prev_unlocked,
                        "previous_percent": float(prev_ach.get("percent") or 0.0),
                        "current_percent": float(curr_ach.get("percent") or 0.0),
                    }
                )
                changed_appids.add(appid)
        elif curr_ach and not prev_ach and int(curr_ach.get("unlocked") or 0) > 0:
            achievement_changes.append(
                {
                    "appid": appid,
                    "name": game["name"],
                    "previous_unlocked": 0,
                    "current_unlocked": int(curr_ach.get("unlocked") or 0),
                    "total": int(curr_ach.get("total") or 0),
                    "delta_unlocked": int(curr_ach.get("unlocked") or 0),
                    "previous_percent": 0.0,
                    "current_percent": float(curr_ach.get("percent") or 0.0),
                }
            )
            changed_appids.add(appid)

    playtime_changes.sort(key=lambda item: -abs(item["delta_minutes"]))
    achievement_changes.sort(key=lambda item: -abs(item["delta_unlocked"]))
    new_games.sort(key=lambda item: item["name"].lower())
    total_delta = sum(item["delta_minutes"] for item in playtime_changes)

    return {
        "generated_at": generated_at,
        "previous_sync_at": previous_library.get("generated_at"),
        "baseline_reset": False,
        "summary": {
            "new_games_count": len(new_games),
            "playtime_changed_count": len(playtime_changes),
            "achievement_changed_count": len(achievement_changes),
            "total_changed_count": len(changed_appids),
            "total_playtime_delta_minutes": total_delta,
        },
        "new_games": new_games,
        "playtime_changes": playtime_changes,
        "achievement_changes": achievement_changes,
        "changed_appids": sorted(changed_appids),
    }


def write_library_csv(path: Path, games: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LIBRARY_CSV_FIELDS)
        writer.writeheader()
        for game in games:
            ach = game.get("achievements") or {}
            writer.writerow(
                {
                    "appid": game["appid"],
                    "name": game["name"],
                    "status": game["status"],
                    "suggested_status": game["suggested_status"],
                    "custom_status": game["custom_status"],
                    "priority": game["priority"],
                    "rating": game["rating"],
                    "playtime_minutes": game["playtime_minutes"],
                    "playtime_hours": game["playtime_hours"],
                    "playtime_2weeks_minutes": game["playtime_2weeks_minutes"],
                    "last_played_at": game["last_played_at"] or "",
                    "achievements_unlocked": ach.get("unlocked", ""),
                    "achievements_total": ach.get("total", ""),
                    "achievement_percent": ach.get("percent", ""),
                    "notes": game["notes"],
                    "steam_url": game["steam_url"],
                    "backloggd_url": game["backloggd_url"],
                }
            )


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def build_library_payload(games: list[dict[str, Any]], generated_at: str, achievements_synced: bool) -> dict[str, Any]:
    total_minutes = sum(g["playtime_minutes"] for g in games)
    status_counts: dict[str, int] = {}
    for game in games:
        status_counts[game["status"]] = status_counts.get(game["status"], 0) + 1
    return {
        "schema_version": 1,
        "generated_at": generated_at,
        "is_sample_data": False,
        "achievements_synced": achievements_synced,
        "summary": {
            "total_games": len(games),
            "total_playtime_minutes": total_minutes,
            "total_playtime_hours": round(total_minutes / 60.0, 1),
            "status_counts": dict(sorted(status_counts.items())),
        },
        "games": games,
    }


def select_games_for_achievements(
    steam_games: list[dict[str, Any]],
    max_requests: int,
) -> list[int]:
    """Prioritize recently played games so achievement syncing stays fast and polite."""
    played = [g for g in steam_games if int(g.get("playtime_forever") or 0) > 0]
    played.sort(
        key=lambda g: (
            -(int(g.get("rtime_last_played") or 0)),
            -(int(g.get("playtime_forever") or 0)),
        )
    )
    return [int(g["appid"]) for g in played[:max_requests]]


def sync(
    api_key: str,
    steam_id: str,
    data_dir: Path,
    docs_data_dir: Path | None,
    sync_achievements: bool = False,
    playing_days_threshold: int = 30,
    max_achievement_requests: int = 250,
    request_delay: float = 0.2,
    dry_run: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    overrides_path = data_dir / "user_overrides.csv"
    library_json_path = data_dir / "library.json"
    changes_json_path = data_dir / "changes.json"
    library_csv_path = data_dir / "library.csv"

    if not dry_run:
        ensure_overrides_file(overrides_path)

    previous_library = load_previous_library(library_json_path)
    if previous_library and not previous_library.get("is_sample_data"):
        previous_by_appid = {int(g["appid"]): g for g in previous_library.get("games", [])}
    else:
        previous_by_appid = {}

    overrides = load_user_overrides(overrides_path)
    steam_games = fetch_owned_games(api_key, steam_id)

    achievements_by_appid: dict[int, dict[str, Any] | None] = {}
    if sync_achievements:
        target_appids = select_games_for_achievements(steam_games, max_achievement_requests)
        for index, appid in enumerate(target_appids):
            achievements_by_appid[appid] = fetch_game_achievements(api_key, steam_id, appid)
            if request_delay > 0 and index < len(target_appids) - 1:
                time.sleep(request_delay)

    now_ts = time.time()
    generated_at = utc_now_iso()
    merged_games = merge_library(
        steam_games=steam_games,
        overrides=overrides,
        achievements_by_appid=achievements_by_appid,
        previous_by_appid=previous_by_appid,
        now_ts=now_ts,
        playing_days_threshold=playing_days_threshold,
    )

    library_payload = build_library_payload(
        games=merged_games,
        generated_at=generated_at,
        achievements_synced=sync_achievements or bool(previous_library and previous_library.get("achievements_synced")),
    )
    changes_payload = compute_changes(merged_games, previous_library, generated_at)

    if not dry_run:
        write_json(library_json_path, library_payload)
        write_json(changes_json_path, changes_payload)
        write_library_csv(library_csv_path, merged_games)
        if docs_data_dir is not None:
            docs_data_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(library_json_path, docs_data_dir / "library.json")
            shutil.copy2(changes_json_path, docs_data_dir / "changes.json")

    return library_payload, changes_payload


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync your Steam library using the official Steam Web API.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Directory for canonical data files.")
    parser.add_argument(
        "--docs-data-dir",
        type=Path,
        default=DEFAULT_DOCS_DATA_DIR,
        help="Mirror directory for GitHub Pages static dashboard JSON files.",
    )
    parser.add_argument("--achievements", action="store_true", help="Fetch achievement progress for played games.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and compute without writing any files.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    api_key = os.environ.get("STEAM_API_KEY", "").strip()
    steam_id = os.environ.get("STEAM_ID", "").strip()

    if not api_key or not steam_id:
        print(
            "Error: STEAM_API_KEY and STEAM_ID environment variables are required.\n"
            "Set them in your shell or as GitHub Actions Secrets before running src/sync.py.",
            file=sys.stderr,
        )
        return 1

    sync_achievements = args.achievements or parse_bool(os.environ.get("SYNC_ACHIEVEMENTS"), default=False)
    playing_days = int(os.environ.get("PLAYING_DAYS_THRESHOLD", "30") or "30")
    max_ach_requests = int(os.environ.get("MAX_ACHIEVEMENT_REQUESTS", "250") or "250")
    delay = float(os.environ.get("REQUEST_DELAY_SECONDS", "0.2") or "0.2")

    try:
        library, changes = sync(
            api_key=api_key,
            steam_id=steam_id,
            data_dir=args.data_dir,
            docs_data_dir=args.docs_data_dir,
            sync_achievements=sync_achievements,
            playing_days_threshold=playing_days,
            max_achievement_requests=max_ach_requests,
            request_delay=delay,
            dry_run=args.dry_run,
        )
    except Exception as exc:  # noqa: BLE001 - provide clear beginner-friendly error
        print(f"Sync failed: {exc}", file=sys.stderr)
        return 1

    summary = library["summary"]
    diff = changes["summary"]
    mode = "[dry-run] " if args.dry_run else ""
    print(
        f"{mode}Synced {summary['total_games']} games ({summary['total_playtime_hours']}h total). "
        f"Changes: {diff['new_games_count']} new, "
        f"{diff['playtime_changed_count']} playtime updates, "
        f"{diff['achievement_changed_count']} achievement updates."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
