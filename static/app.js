/* FTUBE Hybrid Web Application */

const THEMES = {
  green: {
    name: "🟢 Matrix Green",
    bg: "#06130d", border: "#1b4d2e", glow: "rgba(57, 211, 83, 0.45)",
    text: "#56d364", textSub: "#86efac", lyricsBox: "#040d09",
    lyricsText: "#79c0ff", eq1: "#22c55e", eq2: "#4ade80", accent: "#4ade80",
  },
  amber: {
    name: "🟠 Retro Amber",
    bg: "#170c06", border: "#542a0a", glow: "rgba(251, 191, 36, 0.5)",
    text: "#fbbf24", textSub: "#fde047", lyricsBox: "#0d0603",
    lyricsText: "#fde68a", eq1: "#ea580c", eq2: "#fbbf24", accent: "#fbbf24",
  },
  cyan: {
    name: "🔵 Cyber Ice",
    bg: "#061421", border: "#134e7a", glow: "rgba(56, 189, 248, 0.5)",
    text: "#38bdf8", textSub: "#bae6fd", lyricsBox: "#030c14",
    lyricsText: "#a5f3fc", eq1: "#0284c7", eq2: "#38bdf8", accent: "#38bdf8",
  },
  purple: {
    name: "🟣 Midnight Neon",
    bg: "#12081c", border: "#4c1d75", glow: "rgba(192, 132, 252, 0.5)",
    text: "#c084fc", textSub: "#f0abfc", lyricsBox: "#0a0410",
    lyricsText: "#f5d0fe", eq1: "#9333ea", eq2: "#c084fc", accent: "#c084fc",
  },
  ruby: {
    name: "🔴 Stealth Ruby",
    bg: "#1a080b", border: "#5c1620", glow: "rgba(244, 63, 94, 0.5)",
    text: "#fb7185", textSub: "#fecdd3", lyricsBox: "#0f0305",
    lyricsText: "#ffe4e6", eq1: "#e11d48", eq2: "#fb7185", accent: "#fb7185",
  },
};

const state = {
  user: null,
  backend: "sqlite",
  ytdlpAvailable: false,
  authMode: "login",
  theme: localStorage.getItem("ftube_theme") || "green",
  playerMode: localStorage.getItem("ftube_mode") || "mp3",
  musicFilterOnly: true,
  shuffle: false,
  repeatMode: "all", // all | one | off
  showLyrics: false,

  queue: [],
  queueIndex: 0,
  currentTrack: null,
  isPlaying: false,
  lyrics: null,

  recommendations: [],
  recKeyword: "",
  searchResults: [],
  searchQuery: "",
  channels: [],
  selectedChannelId: null,
  channelVideos: [],
  playlists: [],
  expandedPlaylists: new Set(),
  favorites: [],
  history: [],

  ytPlayer: null,
  ytApiReady: false,
  ytReady: false,
  pendingVideoId: null,
  isSeeking: false,
  keepAliveStarted: false,
  modalTrack: null,
};

const $ = (id) => document.getElementById(id);

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showToast(msg) {
  const container = $("toast-container");
  const el = document.createElement("div");
  el.className = "toast-item";
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    throw new Error((data && data.detail) || `요청 오류 (${res.status})`);
  }
  return data;
}

function extractVideoId(url) {
  if (!url) return "";
  const m = url.match(/(?:v=|youtu\.be\/|embed\/|shorts\/)([A-Za-z0-9_-]{11})/);
  return m ? m[1] : "";
}

function formatSeconds(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "00:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function isFavoriteUrl(url) {
  return Boolean(url && state.favorites.some((f) => f.url === url));
}

function applyTheme(themeKey) {
  const key = THEMES[themeKey] ? themeKey : "green";
  state.theme = key;
  localStorage.setItem("ftube_theme", key);
  const t = THEMES[key];
  const root = document.documentElement.style;
  root.setProperty("--lcd-bg", t.bg);
  root.setProperty("--lcd-border", t.border);
  root.setProperty("--lcd-glow", t.glow);
  root.setProperty("--lcd-text", t.text);
  root.setProperty("--lcd-sub", t.textSub);
  root.setProperty("--lcd-lbox", t.lyricsBox);
  root.setProperty("--lcd-ltext", t.lyricsText);
  root.setProperty("--lcd-eq1", t.eq1);
  root.setProperty("--lcd-eq2", t.eq2);
  root.setProperty("--lcd-acc", t.accent);
  $("theme-name-label").textContent = key.toUpperCase();
  renderThemeOptions();
}

function renderThemeOptions() {
  const wrap = $("theme-options");
  wrap.innerHTML = "";
  Object.entries(THEMES).forEach(([key, t]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-sm btn-full" + (state.theme === key ? " btn-active" : "");
    btn.textContent = `${state.theme === key ? "● " : "○ "}${t.name}`;
    btn.onclick = () => {
      applyTheme(key);
      $("theme-menu").classList.add("hidden");
    };
    wrap.appendChild(btn);
  });
}

function applyPlayerMode() {
  const isMp3 = state.playerMode === "mp3";
  localStorage.setItem("ftube_mode", state.playerMode);
  $("mp3-deck").classList.toggle("hidden", !isMp3);
  $("yt-stage").classList.toggle("is-audio-hidden", isMp3);
  $("header-mode-suffix").textContent = isMp3 ? ".MP3 DAP" : ".CINEMA VIDEO";
  $("header-mode-pill").textContent = isMp3 ? "MP3 DAP" : "CINEMA VIDEO";
  $("header-beacon").classList.toggle("video-mode", !isMp3);
  $("btn-mode-switch").textContent = isMp3 ? "🎬 영상 모드로 전환" : "📻 MP3 오디오 모드로 전환";
  renderRecommendations();
}

function ensureAudioKeepAlive() {
  if (state.keepAliveStarted) return;
  state.keepAliveStarted = true;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    const ctx = new AC();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    gain.gain.value = 0.00001;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(0);
  } catch {
    // Ignore autoplay restriction
  }
}

/* YouTube IFrame Player */
window.onYouTubeIframeAPIReady = function () {
  state.ytApiReady = true;
  if (state.pendingVideoId) {
    initOrLoadYouTube(state.pendingVideoId);
  }
};

function initOrLoadYouTube(videoId) {
  if (!videoId) return;
  if (!window.YT || !window.YT.Player) {
    state.pendingVideoId = videoId;
    return;
  }
  state.pendingVideoId = null;

  if (!state.ytPlayer) {
    state.ytPlayer = new window.YT.Player("yt-player-mount", {
      videoId,
      playerVars: {
        autoplay: 1,
        rel: 0,
        modestbranding: 1,
        playsinline: 1,
      },
      events: {
        onReady: (e) => {
          state.ytReady = true;
          const vol = Number($("volume-slider").value || 100);
          e.target.setVolume(vol);
          e.target.playVideo();
        },
        onStateChange: (e) => {
          if (e.data === window.YT.PlayerState.PLAYING) {
            state.isPlaying = true;
            updateDeckDisplay();
          } else if (e.data === window.YT.PlayerState.PAUSED) {
            state.isPlaying = false;
            updateDeckDisplay();
          } else if (e.data === window.YT.PlayerState.ENDED) {
            handleTrackEnded();
          }
        },
      },
    });
  } else if (state.ytReady && typeof state.ytPlayer.loadVideoById === "function") {
    state.ytPlayer.loadVideoById(videoId);
  } else {
    state.pendingVideoId = videoId;
  }
}

function updateMediaSession(track) {
  if (!("mediaSession" in navigator) || !track) return;
  const vid = extractVideoId(track.url);
  navigator.mediaSession.metadata = new MediaMetadata({
    title: track.title || track.raw_title || "FTUBE Track",
    artist: track.artist || "Unknown Artist",
    artwork: vid ? [{ src: `https://i.ytimg.com/vi/${vid}/hqdefault.jpg`, sizes: "480x360", type: "image/jpeg" }] : [],
  });
  navigator.mediaSession.setActionHandler("play", () => togglePlayPause());
  navigator.mediaSession.setActionHandler("pause", () => togglePlayPause());
  navigator.mediaSession.setActionHandler("previoustrack", () => playPrev());
  navigator.mediaSession.setActionHandler("nexttrack", () => playNext());
}

async function playTrack(track, queueList = null, pos = null) {
  if (!track || !track.url) return;
  ensureAudioKeepAlive();

  const vid = extractVideoId(track.url);
  if (!vid) {
    showToast("유효한 YouTube 링크가 아닙니다.");
    return;
  }

  if (Array.isArray(queueList)) {
    state.queue = queueList.map((item) => ({ ...item }));
    state.queueIndex = pos !== null ? pos : 0;
  } else {
    const existingIdx = state.queue.findIndex((q) => q.url === track.url);
    if (existingIdx !== -1) {
      state.queueIndex = existingIdx;
    } else {
      state.queue.push({ ...track });
      state.queueIndex = state.queue.length - 1;
    }
  }

  state.currentTrack = state.queue[state.queueIndex] || track;
  state.isPlaying = true;
  state.lyrics = null;
  updateMediaSession(state.currentTrack);
  updateDeckDisplay();
  renderQueue();
  renderLyricsDrawer();

  initOrLoadYouTube(vid);

  const trackTitle = state.currentTrack.title || state.currentTrack.raw_title || "Track";
  const trackArtist = state.currentTrack.artist || "Unknown Artist";

  apiFetch("/api/history", {
    method: "POST",
    body: JSON.stringify({ title: `${trackTitle} - ${trackArtist}`, url: state.currentTrack.url }),
  })
    .then((res) => {
      state.history = res.history || [];
      renderHistory();
      updateTabCounts();
    })
    .catch(() => {});

  apiFetch(`/api/lyrics?song=${encodeURIComponent(trackTitle)}&artist=${encodeURIComponent(trackArtist)}`)
    .then((res) => {
      if (state.currentTrack && state.currentTrack.url === track.url) {
        state.lyrics = res.lyrics || null;
        updateLyricsSync(0);
        renderLyricsDrawer();
      }
    })
    .catch(() => {});
}

function togglePlayPause() {
  if (!state.currentTrack) {
    if (state.queue.length > 0) {
      playTrack(state.queue[state.queueIndex], state.queue, state.queueIndex);
    }
    return;
  }
  if (!state.ytPlayer || !state.ytReady) return;
  if (state.isPlaying) {
    state.ytPlayer.pauseVideo();
    state.isPlaying = false;
  } else {
    state.ytPlayer.playVideo();
    state.isPlaying = true;
  }
  updateDeckDisplay();
}

async function handleTrackEnded() {
  if (state.repeatMode === "one" && state.ytPlayer && state.ytReady) {
    state.ytPlayer.seekTo(0, true);
    state.ytPlayer.playVideo();
    return;
  }
  await playNext();
}

async function playNext() {
  if (!state.queue.length) return;

  if (state.repeatMode === "one" && state.currentTrack) {
    if (state.ytPlayer && state.ytReady) {
      state.ytPlayer.seekTo(0, true);
      state.ytPlayer.playVideo();
    }
    return;
  }

  let nextIdx;
  if (state.shuffle) {
    if (state.queue.length > 1) {
      const candidates = state.queue.map((_, i) => i).filter((i) => i !== state.queueIndex);
      nextIdx = candidates[Math.floor(Math.random() * candidates.length)];
    } else {
      nextIdx = 0;
    }
  } else {
    nextIdx = state.queueIndex + 1;
    if (nextIdx >= state.queue.length) {
      if (state.repeatMode === "off") {
        state.isPlaying = false;
        if (state.ytPlayer && state.ytReady) state.ytPlayer.stopVideo();
        updateDeckDisplay();
        return;
      }
      // Auto-discover related tracks at queue end
      const cur = state.currentTrack || state.queue[state.queue.length - 1];
      const exclude = state.queue.map((q) => q.url).filter(Boolean).join("|");
      try {
        const res = await apiFetch(
          `/api/related?artist=${encodeURIComponent(cur.artist || "")}&title=${encodeURIComponent(cur.title || cur.raw_title || "")}&exclude=${encodeURIComponent(exclude)}&count=5`
        );
        if (res.tracks && res.tracks.length > 0) {
          state.queue.push(...res.tracks);
          nextIdx = state.queueIndex + 1;
          showToast(`연관 음악 ${res.tracks.length}곡을 대기열에 추가했습니다.`);
        } else {
          nextIdx = 0;
        }
      } catch {
        nextIdx = 0;
      }
    }
  }

  playTrack(state.queue[nextIdx], state.queue, nextIdx);
}

function playPrev() {
  if (!state.queue.length) return;
  const prevIdx = Math.max(0, state.queueIndex - 1);
  playTrack(state.queue[prevIdx], state.queue, prevIdx);
}

function updateDeckDisplay() {
  const trk = state.currentTrack;
  const hasTrack = Boolean(trk && trk.url);
  const title = hasTrack ? (trk.title || trk.raw_title || "Track") : "NO TRACK LOADED";
  const artist = hasTrack ? (trk.artist || "Unknown Artist") : "STANDBY MODE";
  const posText = state.queue.length ? `${String(state.queueIndex + 1).padStart(2, "0")}/${String(state.queue.length).padStart(2, "0")}` : "00/00";

  $("lcd-status").textContent = state.isPlaying ? "▶ PLAYING" : (hasTrack ? "⏸ PAUSED" : "■ STANDBY");
  $("lcd-status").className = state.isPlaying ? "lcd-status-playing" : "lcd-status-idle";
  $("lcd-pos").textContent = `TRK [${posText}]`;
  $("lcd-title").textContent = `🎵 ${title}`;
  $("lcd-artist").textContent = `ARTIST // ${artist}`;

  $("lcd-eq").querySelectorAll(".lcd-eq-bar").forEach((bar) => {
    bar.classList.toggle("active", state.isPlaying);
  });

  $("video-placeholder").classList.toggle("hidden", hasTrack);
  $("video-meta-bar").classList.toggle("hidden", !hasTrack);
  $("video-title-text").textContent = `🎬 ${title}`;
  $("video-channel-text").textContent = trk && trk.channel ? `${artist} · ${trk.channel}` : artist;
  $("video-pos-badge").textContent = `NOW PLAYING [${posText}]`;

  $("btn-play").textContent = state.isPlaying ? "⏸ PAUSE" : "▶ PLAY";
  $("btn-shuffle").textContent = state.shuffle ? "🔀 ON" : "🔀 셔플";
  $("btn-shuffle").classList.toggle("btn-active", state.shuffle);
  const repLabels = { all: "🔁 ALL", one: "🔂 ONE", off: "➡ OFF" };
  $("btn-repeat").textContent = repLabels[state.repeatMode] || "🔁 ALL";
  $("btn-lyrics").textContent = state.showLyrics ? "📜 닫기" : "📜 가사";
  $("btn-deck-fav").textContent = hasTrack && isFavoriteUrl(trk.url) ? "★ FAV" : "☆ FAV";
  $("btn-deck-fav").classList.toggle("btn-active", hasTrack && isFavoriteUrl(trk.url));

  $("mp3-export-bar").classList.toggle("hidden", !(hasTrack && state.ytdlpAvailable));
  if (!hasTrack) {
    $("lcd-lyrics-line").textContent = "[ STANDBY // SELECT A TRACK TO PLAY ]";
  }
}

function updateLyricsSync(currentSec) {
  if (!state.currentTrack) return;
  const lineEl = $("lcd-lyrics-line");
  if (!state.lyrics) {
    lineEl.textContent = "♪ (INSTRUMENTAL / NO LYRICS FOUND) ♪";
    return;
  }
  const lines = state.lyrics.lines || [];
  if (lines.length > 0) {
    let activeIdx = 0;
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].sec <= currentSec + 0.35) activeIdx = i;
      else break;
    }
    lineEl.textContent = `♫ ${lines[activeIdx].text}`;
    const drawerLines = $("lyrics-drawer-body").querySelectorAll(".lyric-line[data-idx]");
    drawerLines.forEach((node) => {
      const isCur = Number(node.dataset.idx) === activeIdx;
      node.classList.toggle("active", isCur);
    });
    return;
  }
  if (state.lyrics.plain) {
    const first = state.lyrics.plain.split("\n").map((s) => s.trim()).find(Boolean);
    lineEl.textContent = first ? `♫ ${first}` : "♪ (NO LYRICS) ♪";
  }
}

function renderLyricsDrawer() {
  const drawer = $("lyrics-drawer");
  drawer.classList.toggle("hidden", !state.showLyrics);
  if (!state.showLyrics) return;

  const title = state.currentTrack ? (state.currentTrack.title || "Track") : "NO TRACK LOADED";
  $("lyrics-drawer-title").textContent = `LYRICS VIEWER // ${title}`;
  const body = $("lyrics-drawer-body");

  if (!state.lyrics || (!state.lyrics.synced && !state.lyrics.plain)) {
    body.innerHTML = `<div class="empty-msg">등록된 가사를 찾을 수 없습니다. (Inst/Cover)</div>`;
    return;
  }
  const lines = state.lyrics.lines || [];
  if (lines.length > 0) {
    body.innerHTML = lines
      .map((l, idx) => `<div class="lyric-line" data-idx="${idx}" data-sec="${l.sec}">${esc(l.text)}</div>`)
      .join("");
    body.querySelectorAll(".lyric-line").forEach((el) => {
      el.onclick = () => {
        if (state.ytPlayer && state.ytReady) {
          state.ytPlayer.seekTo(Number(el.dataset.sec), true);
        }
      };
    });
    return;
  }
  const plainLines = (state.lyrics.plain || "").split("\n").map((s) => s.trim()).filter(Boolean);
  body.innerHTML = plainLines.map((line) => `<div>${esc(line)}</div>`).join("");
}

setInterval(() => {
  if (!state.ytPlayer || !state.ytReady || state.isSeeking) return;
  try {
    const cur = state.ytPlayer.getCurrentTime() || 0;
    const dur = state.ytPlayer.getDuration() || 0;
    $("time-current").textContent = formatSeconds(cur);
    $("time-total").textContent = formatSeconds(dur);
    if (dur > 0) {
      $("seek-slider").max = String(dur);
      $("seek-slider").value = String(cur);
    }
    if (state.isPlaying) {
      updateLyricsSync(cur);
    }
  } catch {
    // Player not ready
  }
}, 400);

/* Queue Rendering */
function renderQueue() {
  $("queue-count").textContent = String(state.queue.length);
  const posText = state.queue.length ? `${String(state.queueIndex + 1).padStart(2, "0")}/${String(state.queue.length).padStart(2, "0")}` : "00/00";
  $("queue-pos-label").textContent = `TRK [${posText}]`;
  $("queue-actions").classList.toggle("hidden", state.queue.length === 0);

  const list = $("queue-list");
  if (!state.queue.length) {
    list.innerHTML = `<div class="queue-empty">🎵<br>[ QUEUE EMPTY ]<br>하단 추천/검색에서 곡을<br>선택하여 재생하세요</div>`;
    return;
  }

  list.innerHTML = "";
  state.queue.forEach((item, idx) => {
    const isCur = idx === state.queueIndex;
    const row = document.createElement("div");
    row.className = "queue-item" + (isCur ? " active" : "");

    const info = document.createElement("div");
    info.className = "queue-item-info";
    info.innerHTML = `
      <div class="queue-item-title">${isCur ? "▶ " : `${String(idx + 1).padStart(2, "0")}. `}${esc(item.title || item.raw_title || "Track")}</div>
      <div class="queue-item-artist">${esc(item.artist || "Unknown")}</div>
    `;
    info.onclick = () => playTrack(item, state.queue, idx);

    const btns = document.createElement("div");
    btns.className = "queue-item-btns";
    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "btn btn-ghost btn-sm";
    playBtn.textContent = "▶";
    playBtn.onclick = () => playTrack(item, state.queue, idx);

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn btn-ghost btn-sm";
    delBtn.textContent = "✕";
    delBtn.onclick = () => {
      state.queue.splice(idx, 1);
      if (state.queueIndex >= state.queue.length) {
        state.queueIndex = Math.max(0, state.queue.length - 1);
      }
      renderQueue();
      updateDeckDisplay();
    };

    btns.append(playBtn, delBtn);
    row.append(info, btns);
    list.appendChild(row);
  });
}

/* Shared Track Card */
function createTrackCard(track, index, options = {}) {
  const {
    queueSource = null,
    showQueueAdd = true,
    showFavToggle = true,
    showPlaylistAdd = true,
    showDeleteBtn = false,
    onDelete = null,
  } = options;

  const card = document.createElement("div");
  card.className = "track-card";

  const displayTitle = track.raw_title || track.title || "Unknown Track";
  const artist = track.artist || "Unknown Artist";
  const channelInfo = track.channel ? ` · ${track.channel}` : "";
  const vid = extractVideoId(track.url);
  const thumbUrl = track.thumbnail || (vid ? `https://i.ytimg.com/vi/${vid}/hqdefault.jpg` : "");
  const musicBadge = track.is_music !== false
    ? `<span class="track-tag-badge badge-music">🎵 MUSIC</span>`
    : `<span class="track-tag-badge badge-video">🎬 VIDEO</span>`;
  const tagsHtml = (track.tags || []).slice(0, 2).map((t) => `<span class="track-tag-badge">${esc(t)}</span>`).join("");

  const top = document.createElement("div");
  top.className = "track-top";
  top.innerHTML = `
    <div class="track-left">
      <div class="track-num">${String(index + 1).padStart(2, "0")}</div>
      ${thumbUrl ? `<img src="${esc(thumbUrl)}" class="track-thumb" loading="lazy" alt="thumb" />` : ""}
      <div class="track-info">
        <div class="track-title-text">${musicBadge}${tagsHtml}${esc(displayTitle)}</div>
        <div class="track-artist-text">${esc(artist)}${esc(channelInfo)}</div>
      </div>
    </div>
    <div class="track-duration">${esc(track.duration || "")}</div>
  `;

  const actions = document.createElement("div");
  actions.className = "track-actions";

  const playBtn = document.createElement("button");
  playBtn.type = "button";
  playBtn.className = "btn btn-primary btn-sm";
  playBtn.textContent = "▶ 재생";
  playBtn.onclick = () => playTrack(track, queueSource || null, queueSource ? index : null);
  actions.appendChild(playBtn);

  if (showPlaylistAdd && state.playlists.length > 0) {
    const plBtn = document.createElement("button");
    plBtn.type = "button";
    plBtn.className = "btn btn-ghost btn-sm";
    plBtn.textContent = "📂 플리 담기";
    plBtn.onclick = () => openPlaylistPicker(track);
    actions.appendChild(plBtn);
  }

  if (showFavToggle) {
    const favBtn = document.createElement("button");
    favBtn.type = "button";
    const favState = isFavoriteUrl(track.url);
    favBtn.className = "btn btn-ghost btn-sm" + (favState ? " btn-active" : "");
    favBtn.textContent = favState ? "★ 해제" : "★ 담기";
    favBtn.onclick = async () => {
      try {
        const res = await apiFetch("/api/favorites/toggle", {
          method: "POST",
          body: JSON.stringify({ title: displayTitle, url: track.url }),
        });
        state.favorites = res.favorites || [];
        updateTabCounts();
        updateDeckDisplay();
        renderAllTrackLists();
      } catch (err) {
        showToast(err.message);
      }
    };
    actions.appendChild(favBtn);
  }

  if (showQueueAdd) {
    const qBtn = document.createElement("button");
    qBtn.type = "button";
    qBtn.className = "btn btn-ghost btn-sm";
    qBtn.textContent = "+ 대기열";
    qBtn.onclick = () => {
      state.queue.push({ ...track });
      renderQueue();
      updateDeckDisplay();
      showToast(`'${track.title || displayTitle}' 대기열 추가 완료`);
    };
    actions.appendChild(qBtn);
  }

  if (showDeleteBtn && onDelete) {
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn btn-ghost btn-sm";
    delBtn.textContent = "삭제";
    delBtn.onclick = () => onDelete(track);
    actions.appendChild(delBtn);
  }

  card.append(top, actions);
  return card;
}

/* Tab Rendering */
function updateTabCounts() {
  $("count-channels").textContent = String(state.channels.length);
  $("count-playlists").textContent = String(state.playlists.length);
  $("count-favorites").textContent = String(state.favorites.length);
  $("count-history").textContent = String(state.history.length);
}

function renderRecommendations() {
  const list = $("rec-list");
  const isMp3 = state.playerMode === "mp3";
  const items = isMp3 ? state.recommendations.filter((t) => t.is_music !== false) : state.recommendations;
  $("rec-caption").textContent = state.recKeyword ? `'${state.recKeyword}' 기반 추천 (${items.length}곡)` : "";
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = `<div class="empty-msg">추천 음원을 불러오지 못했습니다.</div>`;
    return;
  }
  items.forEach((trk, idx) => list.appendChild(createTrackCard(trk, idx, { queueSource: items })));
}

function renderSearchResults() {
  const list = $("search-list");
  const filtered = state.musicFilterOnly
    ? state.searchResults.filter((t) => t.is_music !== false)
    : state.searchResults;
  $("search-caption").textContent = state.searchQuery ? `'${state.searchQuery}' 검색 결과: 총 ${filtered.length}건` : "";
  list.innerHTML = "";
  if (!state.searchQuery) {
    list.innerHTML = `<div class="empty-msg">원하는 곡이나 영상을 검색해 보세요.</div>`;
    return;
  }
  if (!filtered.length) {
    list.innerHTML = `<div class="empty-msg">조건에 맞는 검색 결과가 없습니다.</div>`;
    return;
  }
  filtered.forEach((trk, idx) => list.appendChild(createTrackCard(trk, idx, { queueSource: filtered })));
}

async function loadChannelVideos(channel) {
  $("channel-caption").textContent = "채널 영상을 불러오는 중...";
  $("channel-list").innerHTML = "";
  try {
    const res = await apiFetch(
      `/api/channels/${encodeURIComponent(channel.channel_id)}/videos?channel_name=${encodeURIComponent(channel.channel_name || "")}`
    );
    state.channelVideos = res.tracks || [];
  } catch {
    state.channelVideos = [];
  }
  renderChannelFeed();
}

function renderChannels() {
  const chips = $("channel-chips");
  const banner = $("channel-active-banner");
  chips.innerHTML = "";

  if (!state.channels.length) {
    banner.classList.add("hidden");
    $("channel-caption").textContent = "";
    $("channel-list").innerHTML = `<div class="empty-msg">등록된 유튜브 채널이 없습니다.<br>좋아하는 아티스트, 우타이테, 버튜버의 @핸들을 등록해 보세요.</div>`;
    return;
  }

  if (!state.selectedChannelId || !state.channels.some((c) => c.channel_id === state.selectedChannelId)) {
    state.selectedChannelId = state.channels[0].channel_id;
  }

  state.channels.forEach((ch) => {
    const isSel = ch.channel_id === state.selectedChannelId;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-sm " + (isSel ? "btn-primary" : "btn-ghost");
    btn.textContent = `${isSel ? "▶ " : "📺 "}${ch.channel_name || "Channel"}`;
    btn.onclick = () => {
      state.selectedChannelId = ch.channel_id;
      renderChannels();
      loadChannelVideos(ch);
    };
    chips.appendChild(btn);
  });

  const active = state.channels.find((c) => c.channel_id === state.selectedChannelId) || state.channels[0];
  banner.className = "channel-banner";
  banner.innerHTML = `
    <div>
      <span style="font-weight:700;color:var(--lcd-acc);">📺 ${esc(active.channel_name)}</span>
      <span style="font-size:0.78rem;color:#94a3b8;margin-left:8px;font-family:'Share Tech Mono',monospace;">${esc(active.handle || "")}</span>
    </div>
    <div style="display:flex;align-items:center;gap:10px;">
      <span style="font-size:0.74rem;color:#60a5fa;font-family:'Share Tech Mono',monospace;">LATEST UPLOADS (RSS FEED)</span>
      <button id="btn-delete-channel" type="button" class="btn btn-ghost btn-sm">🗑 채널 삭제</button>
    </div>
  `;
  $("btn-delete-channel").onclick = async () => {
    try {
      const res = await apiFetch(`/api/channels/${encodeURIComponent(active.channel_id)}`, { method: "DELETE" });
      state.channels = res.channels || [];
      state.selectedChannelId = null;
      state.channelVideos = [];
      updateTabCounts();
      renderChannels();
      if (state.channels.length) loadChannelVideos(state.channels[0]);
      showToast(`'${active.channel_name}' 채널이 삭제되었습니다.`);
    } catch (err) {
      showToast(err.message);
    }
  };
}

function renderChannelFeed() {
  if (!state.channels.length) return;
  const active = state.channels.find((c) => c.channel_id === state.selectedChannelId) || state.channels[0];
  $("channel-caption").textContent = `'${active.channel_name}' 업로드 영상 피드 (${state.channelVideos.length}개)`;
  const list = $("channel-list");
  list.innerHTML = "";
  if (!state.channelVideos.length) {
    list.innerHTML = `<div class="empty-msg">채널의 최신 영상을 불러오지 못했습니다.</div>`;
    return;
  }
  state.channelVideos.forEach((trk, idx) => list.appendChild(createTrackCard(trk, idx, { queueSource: state.channelVideos })));
}

function renderPlaylists() {
  const list = $("playlists-list");
  list.innerHTML = "";
  if (!state.playlists.length) {
    list.innerHTML = `<div class="empty-msg">생성된 플레이리스트가 없습니다.</div>`;
    return;
  }
  state.playlists.forEach((pl) => {
    const card = document.createElement("div");
    card.className = "playlist-card";
    const items = pl.items || [];
    const expanded = state.expandedPlaylists.has(pl.id);

    const head = document.createElement("div");
    head.className = "playlist-head";
    head.innerHTML = `
      <div>
        <div class="track-title-text">📂 ${esc(pl.name)}</div>
        <div class="track-artist-text">수록 음원: ${items.length}곡</div>
      </div>
      <div class="track-actions"></div>
    `;
    const btnGroup = head.querySelector(".track-actions");

    if (items.length > 0) {
      const playAll = document.createElement("button");
      playAll.type = "button";
      playAll.className = "btn btn-primary btn-sm";
      playAll.textContent = `▶ 전체 재생 (${items.length}곡)`;
      playAll.onclick = () => playTrack(items[0], items, 0);

      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "btn btn-ghost btn-sm";
      toggleBtn.textContent = expanded ? "▲ 수록곡 접기" : `▼ 수록곡 관리 (${items.length}곡)`;
      toggleBtn.onclick = () => {
        if (expanded) state.expandedPlaylists.delete(pl.id);
        else state.expandedPlaylists.add(pl.id);
        renderPlaylists();
      };
      btnGroup.append(playAll, toggleBtn);
    }

    const delPl = document.createElement("button");
    delPl.type = "button";
    delPl.className = "btn btn-ghost btn-sm";
    delPl.textContent = "삭제";
    delPl.onclick = async () => {
      const res = await apiFetch(`/api/playlists/${pl.id}`, { method: "DELETE" });
      state.playlists = res.playlists || [];
      updateTabCounts();
      renderAllTrackLists();
    };
    btnGroup.appendChild(delPl);
    card.appendChild(head);

    if (expanded && items.length > 0) {
      const sub = document.createElement("div");
      sub.className = "playlist-subitems";
      items.forEach((item, idx) => {
        const row = document.createElement("div");
        row.className = "playlist-subrow";
        row.innerHTML = `<div style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${String(idx + 1).padStart(2, "0")}. ${esc(item.title)} - <span style="color:#94a3b8;">${esc(item.artist || "")}</span></div>`;
        const subBtns = document.createElement("div");
        subBtns.className = "track-actions";

        const pBtn = document.createElement("button");
        pBtn.type = "button";
        pBtn.className = "btn btn-ghost btn-sm";
        pBtn.textContent = "재생";
        pBtn.onclick = () => playTrack(item, items, idx);

        const rBtn = document.createElement("button");
        rBtn.type = "button";
        rBtn.className = "btn btn-ghost btn-sm";
        rBtn.textContent = "제거";
        rBtn.onclick = async () => {
          const res = await apiFetch(`/api/playlists/${pl.id}/tracks?url=${encodeURIComponent(item.url)}`, { method: "DELETE" });
          state.playlists = res.playlists || [];
          updateTabCounts();
          renderPlaylists();
        };

        subBtns.append(pBtn, rBtn);
        row.appendChild(subBtns);
        sub.appendChild(row);
      });
      card.appendChild(sub);
    }

    list.appendChild(card);
  });
}

function renderFavorites() {
  const list = $("favorites-list");
  const playAllBtn = $("btn-fav-play-all");
  playAllBtn.classList.toggle("hidden", state.favorites.length === 0);
  playAllBtn.textContent = `▶ 즐겨찾기 전체 재생 (${state.favorites.length}곡)`;
  list.innerHTML = "";
  if (!state.favorites.length) {
    list.innerHTML = `<div class="empty-msg">즐겨찾기한 음원이 없습니다.</div>`;
    return;
  }
  state.favorites.forEach((trk, idx) => {
    list.appendChild(createTrackCard(trk, idx, {
      queueSource: state.favorites,
      showFavToggle: false,
      showDeleteBtn: true,
      onDelete: async (t) => {
        const res = await apiFetch("/api/favorites/toggle", {
          method: "POST",
          body: JSON.stringify({ title: t.raw_title || t.title, url: t.url }),
        });
        state.favorites = res.favorites || [];
        updateTabCounts();
        updateDeckDisplay();
        renderAllTrackLists();
      },
    }));
  });
}

function renderHistory() {
  const list = $("history-list");
  $("btn-clear-history").classList.toggle("hidden", state.history.length === 0);
  list.innerHTML = "";
  if (!state.history.length) {
    list.innerHTML = `<div class="empty-msg">청취 기록이 없습니다.</div>`;
    return;
  }
  state.history.forEach((trk, idx) => {
    list.appendChild(createTrackCard(trk, idx, {
      queueSource: state.history,
      showDeleteBtn: true,
      onDelete: async (t) => {
        const res = await apiFetch(`/api/history/${t.id}`, { method: "DELETE" });
        state.history = res.history || [];
        updateTabCounts();
        renderHistory();
      },
    }));
  });
}

function renderAllTrackLists() {
  renderRecommendations();
  renderSearchResults();
  renderChannelFeed();
  renderPlaylists();
  renderFavorites();
  renderHistory();
}

function openPlaylistPicker(track) {
  state.modalTrack = track;
  $("pl-picker-title").textContent = `'${(track.title || track.raw_title || "Track").slice(0, 22)}' 담기`;
  const list = $("pl-picker-list");
  list.innerHTML = "";
  state.playlists.forEach((pl) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-ghost btn-full";
    btn.textContent = `➕ ${pl.name} (${(pl.items || []).length}곡)`;
    btn.onclick = async () => {
      try {
        const res = await apiFetch(`/api/playlists/${pl.id}/tracks`, {
          method: "POST",
          body: JSON.stringify({ track }),
        });
        state.playlists = res.playlists || [];
        renderPlaylists();
        $("pl-picker-modal").classList.add("hidden");
        showToast(res.added ? `'${pl.name}'에 추가되었습니다.` : "이미 등록된 곡입니다.");
      } catch (err) {
        showToast(err.message);
      }
    };
    list.appendChild(btn);
  });
  $("pl-picker-modal").classList.remove("hidden");
}

/* Bootstrap & Auth */
async function enterMainApp() {
  $("auth-view").classList.add("hidden");
  $("main-view").classList.remove("hidden");
  $("header-username").textContent = state.user.username;
  applyTheme(state.theme);
  applyPlayerMode();
  updateDeckDisplay();
  renderQueue();

  try {
    const data = await apiFetch("/api/bootstrap");
    state.favorites = data.favorites || [];
    state.playlists = data.playlists || [];
    state.history = data.history || [];
    state.channels = data.channels || [];
    updateTabCounts();
    renderChannels();
    if (state.channels.length > 0) {
      const firstCh = state.channels.find((c) => c.channel_id === state.selectedChannelId) || state.channels[0];
      loadChannelVideos(firstCh);
    }
    renderPlaylists();
    renderFavorites();
    renderHistory();
    updateDeckDisplay();
  } catch (err) {
    showToast(err.message);
  }

  loadRecommendations();
}

async function loadRecommendations() {
  $("rec-caption").textContent = "추천 음원을 불러오는 중...";
  try {
    const res = await apiFetch("/api/recommendations");
    state.recommendations = res.tracks || [];
    state.recKeyword = res.keyword || "음악";
  } catch {
    state.recommendations = [];
  }
  renderRecommendations();
}

function showAuthView(mode = "login") {
  state.authMode = mode;
  $("main-view").classList.add("hidden");
  $("auth-view").classList.remove("hidden");
  const isLogin = mode === "login";
  $("auth-header-login").classList.toggle("hidden", !isLogin);
  $("auth-header-register").classList.toggle("hidden", isLogin);
  $("login-form").classList.toggle("hidden", !isLogin);
  $("register-form").classList.toggle("hidden", isLogin);
  $("btn-toggle-auth-mode").textContent = isLogin ? "계정 생성 (회원가입)" : "로그인 화면으로";
  $("login-error").classList.add("hidden");
  $("reg-error").classList.add("hidden");
}

async function initApp() {
  applyTheme(state.theme);
  try {
    const me = await apiFetch("/api/me");
    state.user = me.user;
    state.backend = me.backend || "sqlite";
    state.ytdlpAvailable = Boolean(me.ytdlp_available);
    $("auth-backend-badge").textContent = `HIGH-RES AUDIO · ${state.backend.toUpperCase()}`;
    if (state.user) {
      await enterMainApp();
    } else {
      showAuthView("login");
    }
  } catch {
    showAuthView("login");
  }
}

/* Event Bindings */
$("btn-toggle-auth-mode").onclick = () => showAuthView(state.authMode === "login" ? "register" : "login");

$("btn-local-start").onclick = async () => {
  try {
    const res = await apiFetch("/api/auth/local", { method: "POST" });
    state.user = res.user;
    await enterMainApp();
  } catch (err) {
    showToast(err.message);
  }
};

$("login-form").onsubmit = async (e) => {
  e.preventDefault();
  const errEl = $("login-error");
  errEl.classList.add("hidden");
  try {
    const res = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: $("login-username").value.trim(),
        password: $("login-password").value,
      }),
    });
    state.user = res.user;
    await enterMainApp();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
};

$("register-form").onsubmit = async (e) => {
  e.preventDefault();
  const errEl = $("reg-error");
  errEl.classList.add("hidden");
  const pw = $("reg-password").value;
  if (pw !== $("reg-password-confirm").value) {
    errEl.textContent = "비밀번호가 일치하지 않습니다.";
    errEl.classList.remove("hidden");
    return;
  }
  try {
    await apiFetch("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ username: $("reg-username").value.trim(), password: pw }),
    });
    showToast("가입이 완료되었습니다. 로그인해 주세요.");
    showAuthView("login");
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
};

$("btn-logout").onclick = async () => {
  await apiFetch("/api/auth/logout", { method: "POST" });
  if (state.ytPlayer && state.ytReady) state.ytPlayer.stopVideo();
  state.user = null;
  state.currentTrack = null;
  state.isPlaying = false;
  state.queue = [];
  state.queueIndex = 0;
  showAuthView("login");
};

$("btn-theme-menu").onclick = (e) => {
  e.stopPropagation();
  $("theme-menu").classList.toggle("hidden");
};

$("btn-open-save-pl").onclick = (e) => {
  e.stopPropagation();
  $("save-pl-popover").classList.toggle("hidden");
};

document.addEventListener("click", (e) => {
  if (!e.target.closest(".theme-dropdown-wrap")) $("theme-menu").classList.add("hidden");
  if (!e.target.closest(".save-pl-wrap")) $("save-pl-popover").classList.add("hidden");
});

$("btn-mode-switch").onclick = () => {
  state.playerMode = state.playerMode === "mp3" ? "video" : "mp3";
  applyPlayerMode();
};

$("btn-prev").onclick = () => playPrev();
$("btn-play").onclick = () => togglePlayPause();
$("btn-next").onclick = () => playNext();

$("btn-shuffle").onclick = () => {
  state.shuffle = !state.shuffle;
  updateDeckDisplay();
};

$("btn-repeat").onclick = () => {
  const next = { all: "one", one: "off", off: "all" };
  state.repeatMode = next[state.repeatMode] || "all";
  updateDeckDisplay();
};

$("btn-lyrics").onclick = () => {
  state.showLyrics = !state.showLyrics;
  updateDeckDisplay();
  renderLyricsDrawer();
};

$("btn-deck-fav").onclick = async () => {
  if (!state.currentTrack) return;
  try {
    const res = await apiFetch("/api/favorites/toggle", {
      method: "POST",
      body: JSON.stringify({
        title: state.currentTrack.raw_title || state.currentTrack.title,
        url: state.currentTrack.url,
      }),
    });
    state.favorites = res.favorites || [];
    updateTabCounts();
    updateDeckDisplay();
    renderAllTrackLists();
  } catch (err) {
    showToast(err.message);
  }
};

$("seek-slider").oninput = () => { state.isSeeking = true; };
$("seek-slider").onchange = () => {
  const val = Number($("seek-slider").value);
  if (state.ytPlayer && state.ytReady) state.ytPlayer.seekTo(val, true);
  state.isSeeking = false;
};

$("volume-slider").oninput = () => {
  const vol = Number($("volume-slider").value);
  if (state.ytPlayer && state.ytReady) {
    state.ytPlayer.unMute();
    state.ytPlayer.setVolume(vol);
  }
  $("btn-mute").textContent = vol === 0 ? "🔇" : "🔊";
};

$("btn-mute").onclick = () => {
  if (!state.ytPlayer || !state.ytReady) return;
  if (state.ytPlayer.isMuted()) {
    state.ytPlayer.unMute();
    $("btn-mute").textContent = "🔊";
  } else {
    state.ytPlayer.mute();
    $("btn-mute").textContent = "🔇";
  }
};

$("btn-mp3-download").onclick = async () => {
  if (!state.currentTrack) return;
  const btn = $("btn-mp3-download");
  const title = state.currentTrack.title || state.currentTrack.raw_title || "audio";
  btn.disabled = true;
  btn.textContent = "🔄 MP3 추출 중... (10~20초)";
  try {
    const res = await fetch(`/api/mp3?url=${encodeURIComponent(state.currentTrack.url)}&title=${encodeURIComponent(title)}`, {
      credentials: "same-origin",
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "MP3 추출에 실패했습니다.");
    }
    const blob = await res.blob();
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = `${title.replace(/[\\/:*?"<>|]/g, "").trim() || "track"}.mp3`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(objUrl);
    showToast("✅ MP3 다운로드가 시작되었습니다.");
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "⬇ MP3 변환 & 저장";
  }
};

$("btn-queue-shuffle").onclick = () => {
  const curUrl = state.currentTrack ? state.currentTrack.url : null;
  for (let i = state.queue.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [state.queue[i], state.queue[j]] = [state.queue[j], state.queue[i]];
  }
  if (curUrl) {
    const newIdx = state.queue.findIndex((q) => q.url === curUrl);
    if (newIdx !== -1) state.queueIndex = newIdx;
  }
  renderQueue();
  updateDeckDisplay();
};

$("btn-queue-clear").onclick = () => {
  state.queue = [];
  state.queueIndex = 0;
  renderQueue();
  updateDeckDisplay();
};

$("save-queue-pl-form").onsubmit = async (e) => {
  e.preventDefault();
  const name = $("save-queue-pl-name").value.trim();
  if (!name || !state.queue.length) return;
  try {
    const items = state.queue.map((q) => ({
      title: q.title || q.raw_title || "Track",
      artist: q.artist || "Unknown Artist",
      url: q.url || "",
      duration: q.duration || "",
      channel: q.channel || "",
    }));
    const res = await apiFetch("/api/playlists", {
      method: "POST",
      body: JSON.stringify({ name, items }),
    });
    state.playlists = res.playlists || [];
    $("save-queue-pl-name").value = "";
    $("save-pl-popover").classList.add("hidden");
    updateTabCounts();
    renderAllTrackLists();
    showToast(`'${name}' 플레이리스트로 저장되었습니다!`);
  } catch (err) {
    showToast(err.message);
  }
};

/* Tabs */
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.onclick = () => {
    const target = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${target}`));
  };
});

$("btn-refresh-rec").onclick = () => loadRecommendations();

$("search-form").onsubmit = async (e) => {
  e.preventDefault();
  const q = $("search-input").value.trim();
  if (!q) return;
  state.searchQuery = q;
  $("search-caption").textContent = "미디어 검색 중...";
  $("search-list").innerHTML = "";
  try {
    const res = await apiFetch(`/api/search?q=${encodeURIComponent(q)}&max_items=30`);
    state.searchResults = res.tracks || [];
  } catch {
    state.searchResults = [];
  }
  renderSearchResults();
};

$("music-filter-check").onchange = (e) => {
  state.musicFilterOnly = e.target.checked;
  renderSearchResults();
};

$("channel-form").onsubmit = async (e) => {
  e.preventDefault();
  const query = $("channel-input").value.trim();
  if (!query) return;
  try {
    const res = await apiFetch("/api/channels", {
      method: "POST",
      body: JSON.stringify({ query }),
    });
    state.channels = res.channels || [];
    if (res.channel && res.channel.channel_id) {
      state.selectedChannelId = res.channel.channel_id;
    }
    $("channel-input").value = "";
    updateTabCounts();
    renderChannels();
    const active = state.channels.find((c) => c.channel_id === state.selectedChannelId) || state.channels[0];
    if (active) loadChannelVideos(active);
    showToast(res.added ? `'${res.channel.name}' 채널이 등록되었습니다!` : "이미 등록된 채널입니다.");
  } catch (err) {
    showToast(err.message);
  }
};

$("new-playlist-form").onsubmit = async (e) => {
  e.preventDefault();
  const name = $("new-playlist-name").value.trim();
  if (!name) return;
  try {
    const res = await apiFetch("/api/playlists", {
      method: "POST",
      body: JSON.stringify({ name }),
    });
    state.playlists = res.playlists || [];
    $("new-playlist-name").value = "";
    updateTabCounts();
    renderAllTrackLists();
  } catch (err) {
    showToast(err.message);
  }
};

$("btn-fav-play-all").onclick = () => {
  if (state.favorites.length) playTrack(state.favorites[0], state.favorites, 0);
};

$("btn-clear-history").onclick = async () => {
  const res = await apiFetch("/api/history", { method: "DELETE" });
  state.history = res.history || [];
  updateTabCounts();
  renderHistory();
};

$("url-form").onsubmit = (e) => {
  e.preventDefault();
  const rawUrl = $("direct-url-input").value.trim();
  if (!rawUrl) return;
  playTrack({ title: "Direct Stream Media", artist: "External Link", url: rawUrl });
};

$("btn-close-pl-modal").onclick = () => $("pl-picker-modal").classList.add("hidden");
$("pl-picker-modal").onclick = (e) => {
  if (e.target === $("pl-picker-modal")) $("pl-picker-modal").classList.add("hidden");
};

initApp();
