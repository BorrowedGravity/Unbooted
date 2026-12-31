# Unbooted

An automated, zero-dependency Steam library sync and static dashboard powered by the **official Steam Web API** and **GitHub Pages**.

Click **Use this template** to get your own searchable backlog tracker that updates automatically on a schedule—no server, database, or scraping required.

## Features

- **Official Steam Web API only**: Fetches owned games, playtime, last played timestamps, and optional achievement progress via `api.steampowered.com`.
- **Safe manual overrides**: Edit `data/user_overrides.csv` (status, priority, rating, personal notes) in any spreadsheet app or on GitHub. Syncing **never overwrites** your edits.
- **Automatic status suggestions**: Suggests `Unplayed`, `Playing`, `Paused`, or `Completed` for games you haven't manually categorized.
- **Change tracking**: Compares each run against the previous snapshot and writes `data/changes.json` (new games, playtime deltas, achievement deltas).
- **Spreadsheet export**: Generates `data/library.csv` on every sync.
- **Clean static dashboard (`docs/`)**: Vanilla HTML/CSS/JS with **3 themes** (`01. BIOS`, `02. SLATE`, `03. ARCHIVE`), independent **Grid / List** view toggle, search, status filters, a **Changed Since Last Sync** filter, sorting, summary stats, and direct links to **Open on Steam** and **Search on Backloggd**.
- **Colorblind-friendly by design**: Every status and change badge uses distinct geometric symbols (`▶`, `❚❚`, `○`, `✓`, `×`, `★`, `▲`, `🏆`) and border styles—never color alone.
- **Works out of the box**: Ships with realistic sample data so you can preview the dashboard immediately.

## Quick Setup ("Use this template")

### 1. Create your repository

1. Click **Use this template** → **Create a new repository** on [`BorrowedGravity/unbooted`](https://github.com/BorrowedGravity/unbooted).
2. Name your new repository (e.g. `my-steam-backlog`).

### 2. Get your Steam Web API Key

1. Sign in at the [Steam Web API Key page](https://steamcommunity.com/dev/apikey).
2. Enter any domain name (for example, `localhost` or your GitHub Pages domain) and register to get your key.
3. Keep this key private—**never commit it to your repository**.

### 3. Find your SteamID64

Your SteamID64 is a 17-digit number (e.g. `76561198000000000`).

- In Steam, go to **Account details**—your Steam ID is shown right under your account name.
- Or check your profile URL if it looks like `steamcommunity.com/profiles/76561198...` (that number is your SteamID64).

### 4. Make sure Steam Game Details are Public

The official Steam Web API cannot read owned games if your privacy settings hide them.

1. Open your Steam Profile → **Edit Profile** → **Privacy Settings**.
2. Set **My profile** to **Public**.
3. Set **Game details** to **Public** (uncheck *"Always keep my total playtime private"* if you want playtime synced).

### 5. Add GitHub Actions Secrets

In your new repository:

1. Go to **Settings** → **Secrets and variables** → **Actions**.
2. Under **Secrets**, click **New repository secret** and add:
   - `STEAM_API_KEY` — your Steam Web API key
   - `STEAM_ID` — your 17-digit SteamID64

#### Optional Repository Variables

Under **Settings** → **Secrets and variables** → **Actions** → **Variables**, you can optionally add:

| Variable | Default | Description |
| --- | --- | --- |
| `SYNC_ACHIEVEMENTS` | `false` | Set to `true` to fetch achievement progress for played games. |
| `PLAYING_DAYS_THRESHOLD` | `30` | Days since last played before a game shifts from `Playing` to `Paused`. |
| `MAX_ACHIEVEMENT_REQUESTS` | `250` | Safety cap on achievement API calls per run (most recently played games first). |

### 6. Enable GitHub Pages

1. Go to **Settings** → **Pages**.
2. Under **Build and deployment**, set **Source** to **Deploy from a branch**.
3. Select branch `main` and folder **`/docs`**, then click **Save**.
4. After a minute, your dashboard will be live at `https://<your-username>.github.io/<your-repo>/`.

### 7. Run your first sync

1. Go to the **Actions** tab.
2. Select **Sync Steam Library**.
3. Click **Run workflow** → **Run workflow**.

The workflow will fetch your library, replace the sample data with your real games, export `data/library.csv`, mirror the JSON files into `docs/data/`, and commit only when changes exist.

> **Schedule**: By default, the workflow runs weekly (Sundays at 06:00 UTC). To sync daily, change the cron expression in `.github/workflows/sync.yml` from `'0 6 * * 0'` to `'0 6 * * *'`.

---

## Customizing Your Backlog (`data/user_overrides.csv`)

Edit `data/user_overrides.csv` directly on GitHub or in Excel / Google Sheets. Syncing only **reads** this file and never overwrites your rows.

```csv
appid,name,status,priority,rating,notes
1145360,Hades,Playing,High,9.5,Aiming for the epilogue and higher heat runs.
367520,Hollow Knight,Paused,High,9,Need to return and finish the pantheons.
```

- `appid`: Required. Steam's numeric app ID (also shown in each game's Steam Store URL).
- `name`: Optional label for your own readability.
- `status`: Overrides the auto-suggested status (e.g. `Playing`, `Paused`, `Unplayed`, `Completed`, `Dropped`, or any custom label).
- `priority`: Optional (`High`, `Medium`, `Low`, etc.).
- `rating`: Optional numeric score (e.g. `9.5`).
- `notes`: Optional personal notes shown on the dashboard and searchable.

## How Automatic Status Suggestions Work

When you don't set a custom `status` in `data/user_overrides.csv`:

1. **`Completed`**: 100% achievements unlocked (when achievement syncing is enabled).
2. **`Unplayed`**: 0 minutes total playtime.
3. **`Playing`**: Played within the last 30 days (configurable via `PLAYING_DAYS_THRESHOLD`).
4. **`Paused`**: Played before, but not in the last 30 days.

## Repository Structure

```text
unbooted/
├── .github/workflows/
│   └── sync.yml              # Scheduled & manual GitHub Actions sync
├── data/
│   ├── user_overrides.csv    # User-owned statuses, priority, rating, notes
│   ├── library.json          # Full merged Steam library snapshot
│   ├── changes.json          # Diff since the previous sync
│   └── library.csv           # Spreadsheet-friendly export
├── docs/
│   ├── data/                 # Auto-mirrored JSON files for GitHub Pages
│   ├── index.html            # Static dashboard
│   ├── styles.css            # Clean dark theme
│   ├── app.js                # Client-side search, filters, sorting
│   └── .nojekyll             # Serve static assets directly on Pages
├── src/
│   └── sync.py               # Zero-dependency Python sync script
├── tests/
│   └── test_sync.py          # Unit tests (no network required)
├── .gitignore
├── LICENSE
└── README.md
```

## Local Usage & Testing

Requires Python 3.10+. No `pip install` needed.

```bash
# Run unit tests
python3 -m unittest discover -s tests

# Preview the dashboard locally
python3 -m http.server 8000 --directory docs

# Run a real sync locally (dry run first)
STEAM_API_KEY="your_key" STEAM_ID="76561198..." python3 src/sync.py --dry-run

# Sync and write files
STEAM_API_KEY="your_key" STEAM_ID="76561198..." python3 src/sync.py
```

## License

MIT — see [LICENSE](LICENSE).
