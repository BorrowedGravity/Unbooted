(function () {
  "use strict";

  const PRIORITY_RANK = {
    high: 3,
    medium: 2,
    low: 1,
  };

  const DEFAULT_STATUS_ORDER = ["Playing", "Paused", "Unplayed", "Completed", "Dropped"];

  const STATUS_SYMBOLS = {
    playing: "▶",
    paused: "❚❚",
    unplayed: "○",
    completed: "✓",
    dropped: "×",
  };

  function statusSymbol(status) {
    return STATUS_SYMBOLS[(status || "").trim().toLowerCase()] || "▪";
  }

  function formatStatusLabel(status) {
    if (!status || status === "All") return "All";
    return `${statusSymbol(status)} ${status}`;
  }

  const state = {
    library: null,
    changes: null,
    games: [],
    search: "",
    status: "All",
    sort: "last_played",
    onlyChanged: false,
    changedSet: new Set(),
    changeBadgesByAppid: new Map(),
  };

  const els = {
    sampleBadge: document.getElementById("sample-badge"),
    sampleBanner: document.getElementById("sample-banner"),
    dismissSampleBanner: document.getElementById("dismiss-sample-banner"),
    errorBanner: document.getElementById("error-banner"),
    lastSync: document.getElementById("last-sync"),
    statTotal: document.getElementById("stat-total"),
    statHours: document.getElementById("stat-hours"),
    statPlaying: document.getElementById("stat-playing"),
    statUnplayed: document.getElementById("stat-unplayed"),
    statCompleted: document.getElementById("stat-completed"),
    statChanged: document.getElementById("stat-changed"),
    statChangedBtn: document.getElementById("stat-changed-btn"),
    changesPanel: document.getElementById("changes-panel"),
    changesMeta: document.getElementById("changes-meta"),
    toggleChangesDetails: document.getElementById("toggle-changes-details"),
    changesDetails: document.getElementById("changes-details"),
    searchInput: document.getElementById("search-input"),
    sortSelect: document.getElementById("sort-select"),
    changedFilterBtn: document.getElementById("changed-filter-btn"),
    statusFilters: document.getElementById("status-filters"),
    resultsCount: document.getElementById("results-count"),
    clearFiltersBtn: document.getElementById("clear-filters-btn"),
    gamesGrid: document.getElementById("games-grid"),
    emptyState: document.getElementById("empty-state"),
    emptyResetBtn: document.getElementById("empty-reset-btn"),
  };

  function formatDate(isoString) {
    if (!isoString) return "Never played";
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return "Unknown";
    return date.toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
  }

  function formatHours(minutes) {
    const hours = (minutes || 0) / 60;
    if (hours === 0) return "0h";
    if (hours < 1) return `${minutes}m`;
    return `${hours.toFixed(1)}h`;
  }

  function formatDeltaMinutes(minutes) {
    const sign = minutes >= 0 ? "+" : "-";
    const abs = Math.abs(minutes);
    if (abs < 60) return `${sign}${abs}m`;
    return `${sign}${(abs / 60).toFixed(1)}h`;
  }

  function statusClass(status) {
    const key = (status || "").trim().toLowerCase();
    if (key === "playing") return "status-playing";
    if (key === "paused") return "status-paused";
    if (key === "completed") return "status-completed";
    if (key === "unplayed") return "status-unplayed";
    if (key === "dropped") return "status-dropped";
    return "";
  }

  function buildSteamHeaderUrl(appid) {
    return `https://cdn.akamai.steamstatic.com/steam/apps/${encodeURIComponent(appid)}/header.jpg`;
  }

  function buildBackloggdUrl(game) {
    if (game.backloggd_url) return game.backloggd_url;
    return `https://backloggd.com/search/games/${encodeURIComponent(game.name || "")}`;
  }

  function buildSteamUrl(game) {
    if (game.steam_url) return game.steam_url;
    return `https://store.steampowered.com/app/${encodeURIComponent(game.appid)}`;
  }

  function indexChanges(changes) {
    state.changedSet = new Set();
    state.changeBadgesByAppid = new Map();
    if (!changes) return;

    (changes.changed_appids || []).forEach((appid) => state.changedSet.add(Number(appid)));

    function pushBadge(appid, text, title, isNew) {
      const id = Number(appid);
      if (!state.changeBadgesByAppid.has(id)) {
        state.changeBadgesByAppid.set(id, []);
      }
      state.changeBadgesByAppid.get(id).push({ text, title, isNew: Boolean(isNew) });
    }

    (changes.new_games || []).forEach((item) => {
      pushBadge(item.appid, "★ NEW", "Added to your Steam library since the last sync", true);
    });
    (changes.playtime_changes || []).forEach((item) => {
      const delta = formatDeltaMinutes(item.delta_minutes);
      pushBadge(item.appid, `▲ ${delta}`, `${delta} playtime since the last sync`, false);
    });
    (changes.achievement_changes || []).forEach((item) => {
      const sign = item.delta_unlocked >= 0 ? "+" : "";
      const count = item.delta_unlocked;
      const word = Math.abs(count) === 1 ? "achievement" : "achievements";
      pushBadge(
        item.appid,
        `🏆 ${sign}${count}`,
        `${sign}${count} ${word} unlocked since the last sync (${item.current_unlocked}/${item.total})`,
        false
      );
    });
  }

  function renderSummary() {
    const games = state.games;
    const totalMinutes = games.reduce((sum, g) => sum + (Number(g.playtime_minutes) || 0), 0);
    const counts = {};
    games.forEach((g) => {
      const s = g.status || "Unplayed";
      counts[s] = (counts[s] || 0) + 1;
    });

    els.statTotal.textContent = String(games.length);
    els.statHours.textContent = `${(totalMinutes / 60).toFixed(1)}h`;
    els.statPlaying.textContent = String(counts.Playing || 0);
    els.statUnplayed.textContent = String(counts.Unplayed || 0);
    els.statCompleted.textContent = String(counts.Completed || 0);
    els.statChanged.textContent = String(state.changedSet.size);

    if (state.library && state.library.generated_at) {
      els.lastSync.textContent = `Last synced: ${formatDate(state.library.generated_at)}`;
    } else {
      els.lastSync.textContent = "Library snapshot loaded";
    }

    const isSample = Boolean(state.library && state.library.is_sample_data);
    els.sampleBadge.classList.toggle("hidden", !isSample);
    els.sampleBanner.classList.toggle("hidden", !isSample);
  }

  function renderChangesPanel() {
    const changes = state.changes;
    if (!changes || !changes.summary) {
      els.changesPanel.classList.add("hidden");
      return;
    }

    const s = changes.summary;
    const total = Number(s.total_changed_count || 0);
    if (total === 0) {
      els.changesPanel.classList.add("hidden");
      return;
    }

    els.changesPanel.classList.remove("hidden");
    const parts = [];
    if (s.new_games_count > 0) parts.push(`${s.new_games_count} new`);
    if (s.playtime_changed_count > 0) {
      parts.push(`${s.playtime_changed_count} playtime (${formatDeltaMinutes(s.total_playtime_delta_minutes || 0)})`);
    }
    if (s.achievement_changed_count > 0) {
      parts.push(`${s.achievement_changed_count} achievement updates`);
    }
    const sinceText = changes.previous_sync_at ? ` since ${formatDate(changes.previous_sync_at)}` : "";
    els.changesMeta.textContent = `${total} game${total === 1 ? "" : "s"} updated${sinceText}: ${parts.join(" · ")}.`;

    els.changesDetails.innerHTML = "";

    function addGroup(title, items, formatRight) {
      if (!items || items.length === 0) return;
      const group = document.createElement("div");
      group.className = "change-group";
      const heading = document.createElement("h3");
      heading.textContent = title;
      const list = document.createElement("ul");
      list.className = "change-list";

      items.slice(0, 8).forEach((item) => {
        const li = document.createElement("li");
        const name = document.createElement("span");
        name.textContent = item.name;
        const delta = document.createElement("span");
        delta.className = "change-delta";
        delta.textContent = formatRight(item);
        li.append(name, delta);
        list.appendChild(li);
      });

      group.append(heading, list);
      els.changesDetails.appendChild(group);
    }

    addGroup("New Games", changes.new_games, () => "Added");
    addGroup("Playtime", changes.playtime_changes, (item) => formatDeltaMinutes(item.delta_minutes));
    addGroup("Achievements", changes.achievement_changes, (item) => {
      const sign = item.delta_unlocked >= 0 ? "+" : "";
      return `${sign}${item.delta_unlocked} (${item.current_unlocked}/${item.total})`;
    });
  }

  function renderStatusFilters() {
    const counts = { All: state.games.length };
    const statusSet = new Set();

    state.games.forEach((g) => {
      const s = g.status || "Unplayed";
      counts[s] = (counts[s] || 0) + 1;
      statusSet.add(s);
    });

    const ordered = ["All"];
    DEFAULT_STATUS_ORDER.forEach((s) => {
      if (statusSet.has(s)) {
        ordered.push(s);
        statusSet.delete(s);
      }
    });
    Array.from(statusSet)
      .sort((a, b) => a.localeCompare(b))
      .forEach((s) => ordered.push(s));

    els.statusFilters.innerHTML = "";
    ordered.forEach((status) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `pill${state.status === status ? " active" : ""}`;
      button.setAttribute("aria-pressed", String(state.status === status));

      const label = document.createTextNode(formatStatusLabel(status));
      const countSpan = document.createElement("span");
      countSpan.className = "pill-count";
      countSpan.textContent = String(counts[status] || 0);

      button.append(label, countSpan);
      button.addEventListener("click", () => {
        state.status = status;
        renderStatusFilters();
        renderGames();
      });
      els.statusFilters.appendChild(button);
    });
  }

  function getFilteredAndSortedGames() {
    const query = state.search.trim().toLowerCase();

    const filtered = state.games.filter((game) => {
      if (state.status !== "All" && (game.status || "Unplayed") !== state.status) {
        return false;
      }
      if (state.onlyChanged && !state.changedSet.has(Number(game.appid))) {
        return false;
      }
      if (query) {
        const haystack = `${game.name || ""} ${game.notes || ""}`.toLowerCase();
        if (!haystack.includes(query)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      switch (state.sort) {
        case "playtime":
          return (b.playtime_minutes || 0) - (a.playtime_minutes || 0) || a.name.localeCompare(b.name);
        case "name":
          return a.name.localeCompare(b.name);
        case "achievements": {
          const ap = a.achievements ? Number(a.achievements.percent || 0) : -1;
          const bp = b.achievements ? Number(b.achievements.percent || 0) : -1;
          return bp - ap || a.name.localeCompare(b.name);
        }
        case "rating": {
          const ar = parseFloat(a.rating);
          const br = parseFloat(b.rating);
          const av = Number.isNaN(ar) ? -1 : ar;
          const bv = Number.isNaN(br) ? -1 : br;
          return bv - av || a.name.localeCompare(b.name);
        }
        case "priority": {
          const ap = PRIORITY_RANK[(a.priority || "").toLowerCase()] || 0;
          const bp = PRIORITY_RANK[(b.priority || "").toLowerCase()] || 0;
          return bp - ap || (b.last_played_ts || 0) - (a.last_played_ts || 0) || a.name.localeCompare(b.name);
        }
        case "last_played":
        default:
          return (
            (b.last_played_ts || 0) - (a.last_played_ts || 0) ||
            (b.playtime_minutes || 0) - (a.playtime_minutes || 0) ||
            a.name.localeCompare(b.name)
          );
      }
    });

    return filtered;
  }

  function createGameCard(game) {
    const card = document.createElement("article");
    card.className = "game-card";

    // Header media
    const media = document.createElement("div");
    media.className = "game-media";

    const img = document.createElement("img");
    img.src = buildSteamHeaderUrl(game.appid);
    img.alt = game.name;
    img.loading = "lazy";
    img.addEventListener("error", () => {
      img.remove();
      const fallback = document.createElement("div");
      fallback.className = "game-media-fallback";
      fallback.textContent = game.name;
      media.insertBefore(fallback, media.firstChild);
    });
    media.appendChild(img);

    const badges = document.createElement("div");
    badges.className = "media-badges";

    const statusBadge = document.createElement("span");
    statusBadge.className = `status-badge ${statusClass(game.status)}`;
    statusBadge.textContent = formatStatusLabel(game.status || "Unplayed");
    if (game.custom_status) {
      statusBadge.title = `Custom status (auto-suggested: ${game.suggested_status || "—"})`;
    }
    badges.appendChild(statusBadge);

    const changeBadges = state.changeBadgesByAppid.get(Number(game.appid)) || [];
    if (changeBadges.length > 0) {
      const pillsWrap = document.createElement("div");
      pillsWrap.className = "change-pills";
      changeBadges.forEach((b) => {
        const pill = document.createElement("span");
        pill.className = `change-pill${b.isNew ? " change-pill-new" : ""}`;
        pill.textContent = b.text;
        if (b.title) pill.title = b.title;
        pillsWrap.appendChild(pill);
      });
      badges.appendChild(pillsWrap);
    }

    media.appendChild(badges);
    card.appendChild(media);

    // Body
    const body = document.createElement("div");
    body.className = "game-body";

    const title = document.createElement("h3");
    title.className = "game-title";
    title.textContent = game.name;
    body.appendChild(title);

    const meta = document.createElement("div");
    meta.className = "game-meta";
    const playtimeSpan = document.createElement("span");
    playtimeSpan.textContent = `Played: ${formatHours(game.playtime_minutes)}`;
    const lastPlayedSpan = document.createElement("span");
    lastPlayedSpan.textContent = `Last: ${formatDate(game.last_played_at)}`;
    meta.append(playtimeSpan, lastPlayedSpan);
    body.appendChild(meta);

    if (game.priority || game.rating) {
      const tags = document.createElement("div");
      tags.className = "game-tags";
      if (game.priority) {
        const pTag = document.createElement("span");
        const pKey = game.priority.toLowerCase();
        pTag.className = `mini-tag${pKey === "high" ? " mini-tag-high" : pKey === "medium" ? " mini-tag-medium" : ""}`;
        pTag.textContent = `Priority: ${game.priority}`;
        tags.appendChild(pTag);
      }
      if (game.rating) {
        const rTag = document.createElement("span");
        rTag.className = "mini-tag mini-tag-rating";
        rTag.textContent = `Rating: ${game.rating}/10`;
        tags.appendChild(rTag);
      }
      body.appendChild(tags);
    }

    if (game.achievements && game.achievements.total > 0) {
      const achRow = document.createElement("div");
      achRow.className = "achievement-row";

      const achLabel = document.createElement("div");
      achLabel.className = "achievement-label";
      const left = document.createElement("span");
      left.textContent = `Achievements: ${game.achievements.unlocked}/${game.achievements.total}`;
      const right = document.createElement("span");
      right.textContent = `${Number(game.achievements.percent).toFixed(0)}%`;
      achLabel.append(left, right);

      const track = document.createElement("div");
      track.className = "progress-track";
      const fill = document.createElement("div");
      fill.className = "progress-fill";
      fill.style.width = `${Math.max(0, Math.min(100, Number(game.achievements.percent) || 0))}%`;
      track.appendChild(fill);

      achRow.append(achLabel, track);
      body.appendChild(achRow);
    }

    if (game.notes) {
      const notes = document.createElement("p");
      notes.className = "game-notes";
      notes.textContent = game.notes;
      body.appendChild(notes);
    }

    const actions = document.createElement("div");
    actions.className = "game-actions";

    const steamLink = document.createElement("a");
    steamLink.className = "btn";
    steamLink.href = buildSteamUrl(game);
    steamLink.target = "_blank";
    steamLink.rel = "noopener noreferrer";
    steamLink.textContent = "Open on Steam";

    const backloggdLink = document.createElement("a");
    backloggdLink.className = "btn";
    backloggdLink.href = buildBackloggdUrl(game);
    backloggdLink.target = "_blank";
    backloggdLink.rel = "noopener noreferrer";
    backloggdLink.textContent = "Search on Backloggd";

    actions.append(steamLink, backloggdLink);
    body.appendChild(actions);

    card.appendChild(body);
    return card;
  }

  function syncChangedToggleUi() {
    els.changedFilterBtn.classList.toggle("active", state.onlyChanged);
    els.changedFilterBtn.setAttribute("aria-pressed", String(state.onlyChanged));
    els.statChangedBtn.classList.toggle("active", state.onlyChanged);
  }

  function renderGames() {
    const games = getFilteredAndSortedGames();
    els.resultsCount.textContent = `${games.length} game${games.length === 1 ? "" : "s"}`;

    const hasActiveFilter = state.search.trim() !== "" || state.status !== "All" || state.onlyChanged;
    els.clearFiltersBtn.classList.toggle("hidden", !hasActiveFilter);
    syncChangedToggleUi();

    els.gamesGrid.innerHTML = "";
    if (games.length === 0) {
      els.emptyState.classList.remove("hidden");
      return;
    }

    els.emptyState.classList.add("hidden");
    const fragment = document.createDocumentFragment();
    games.forEach((game) => fragment.appendChild(createGameCard(game)));
    els.gamesGrid.appendChild(fragment);
  }

  function resetFilters() {
    state.search = "";
    state.status = "All";
    state.onlyChanged = false;
    els.searchInput.value = "";
    renderStatusFilters();
    renderGames();
  }

  function bindEvents() {
    els.searchInput.addEventListener("input", (event) => {
      state.search = event.target.value;
      renderGames();
    });

    els.sortSelect.addEventListener("change", (event) => {
      state.sort = event.target.value;
      renderGames();
    });

    const toggleChanged = () => {
      state.onlyChanged = !state.onlyChanged;
      renderGames();
    };
    els.changedFilterBtn.addEventListener("click", toggleChanged);
    els.statChangedBtn.addEventListener("click", toggleChanged);

    els.clearFiltersBtn.addEventListener("click", resetFilters);
    els.emptyResetBtn.addEventListener("click", resetFilters);

    els.dismissSampleBanner.addEventListener("click", () => {
      els.sampleBanner.classList.add("hidden");
    });

    els.toggleChangesDetails.addEventListener("click", () => {
      const isHidden = els.changesDetails.classList.toggle("hidden");
      els.toggleChangesDetails.textContent = isHidden ? "Show log" : "Hide log";
      els.toggleChangesDetails.setAttribute("aria-expanded", String(!isHidden));
    });

    const viewButtons = document.querySelectorAll("[data-view-choice]");
    const VALID_VIEWS = new Set(["grid", "list"]);
    function applyView(view) {
      const valid = VALID_VIEWS.has(view) ? view : "grid";
      document.documentElement.setAttribute("data-view", valid);
      try {
        localStorage.setItem("unbooted-view", valid);
      } catch (_err) {
        // Ignore storage errors in private browsing.
      }
      viewButtons.forEach((btn) => {
        const active = btn.getAttribute("data-view-choice") === valid;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-pressed", String(active));
      });
    }

    let savedView = "grid";
    try {
      savedView = localStorage.getItem("unbooted-view") || "grid";
    } catch (_err) {
      savedView = "grid";
    }
    applyView(savedView);

    viewButtons.forEach((btn) => {
      btn.addEventListener("click", () => applyView(btn.getAttribute("data-view-choice")));
    });

    const themeButtons = document.querySelectorAll("[data-theme-choice]");
    const VALID_THEMES = new Set(["terminal", "slate", "editorial"]);
    function applyTheme(theme) {
      const valid = VALID_THEMES.has(theme) ? theme : "terminal";
      document.documentElement.setAttribute("data-theme", valid);
      try {
        localStorage.setItem("unbooted-theme", valid);
      } catch (_err) {
        // Ignore storage errors in private browsing.
      }
      themeButtons.forEach((btn) => {
        const active = btn.getAttribute("data-theme-choice") === valid;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-pressed", String(active));
      });
    }

    let savedTheme = "terminal";
    try {
      savedTheme = localStorage.getItem("unbooted-theme") || "terminal";
    } catch (_err) {
      savedTheme = "terminal";
    }
    applyTheme(savedTheme);

    themeButtons.forEach((btn) => {
      btn.addEventListener("click", () => applyTheme(btn.getAttribute("data-theme-choice")));
    });
  }

  async function fetchJsonWithFallback(paths) {
    for (const path of paths) {
      try {
        const res = await fetch(path, { cache: "no-store" });
        if (res.ok) return await res.json();
      } catch (_err) {
        // Try next path.
      }
    }
    return null;
  }

  async function init() {
    bindEvents();

    const library = await fetchJsonWithFallback(["./data/library.json", "../data/library.json"]);
    if (!library || !Array.isArray(library.games)) {
      els.lastSync.textContent = "Unable to load library data.";
      els.errorBanner.textContent =
        "Could not load library.json. Serve the docs/ directory over HTTP or deploy via GitHub Pages.";
      els.errorBanner.classList.remove("hidden");
      return;
    }

    const changes = await fetchJsonWithFallback(["./data/changes.json", "../data/changes.json"]);

    state.library = library;
    state.changes = changes;
    state.games = library.games;

    indexChanges(changes);
    renderSummary();
    renderChangesPanel();
    renderStatusFilters();
    renderGames();
  }

  init();
})();
