// @ts-check
/** <audio-player>: the one player used everywhere (D44; Figma "The player", section 9).
 *
 *  <audio-player src="/msfiles/176/media.mp3"></audio-player>        a local audio file
 *  <audio-player youtube="dQw4w9WgXcQ" video-toggle></audio-player>  a YouTube video, played through
 *        YouTube's own player (hidden until "Show video" is pressed; the video appears right after)
 *  Attributes: big (the large layout), start/end (seconds: play only that stretch, e.g. a clip),
 *  video-toggle (YouTube only: adds the "Show video" button).
 *  Any child elements are kept and shown at the end of the bar (extra buttons).
 *
 *  Only one player plays at a time on a page. Volume is remembered across pages.
 *  Methods: play(), pause(), toggle(), seek(seconds), reload() (a file player: fetch the file again,
 *  e.g. once the server has finished making it). Properties: currentTime, duration, paused.
 *  Events: "tick" (detail {t, duration}) several times a second while playing and after a seek,
 *  "play", "pause".
 */
import { clock } from "./ui.js";

const SPEEDS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2];
const VOLUME_KEY = "mba-volume";

/** @returns {number} */
function savedVolume() {
  const v = parseFloat(localStorage.getItem(VOLUME_KEY) || "1");
  return isFinite(v) ? Math.min(1, Math.max(0, v)) : 1;
}

/** @param {string} name */
function icon(name) {
  return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
}

/** @type {Promise<any> | null} */
let ytReady = null;
/** Loads YouTube's player API once. @returns {Promise<any>} */
function loadYouTube() {
  if (ytReady) return ytReady;
  ytReady = new Promise((resolve) => {
    const w = /** @type {any} */ (window);
    if (w.YT && w.YT.Player) return resolve(w.YT);
    const prev = w.onYouTubeIframeAPIReady;
    w.onYouTubeIframeAPIReady = () => { if (prev) prev(); resolve(w.YT); };
    const s = document.createElement("script");
    s.src = "https://www.youtube.com/iframe_api";
    document.head.appendChild(s);
  });
  return ytReady;
}

/** A plain <audio> file behind the common engine interface. */
class FileEngine {
  /** @param {string} src @param {() => void} onChange */
  constructor(src, onChange) {
    this.a = new Audio();
    this.a.preload = "metadata";
    this.src = src;
    this.a.src = src;
    for (const ev of ["play", "pause", "timeupdate", "loadedmetadata", "durationchange", "seeked", "ended", "ratechange"])
      this.a.addEventListener(ev, onChange);
  }
  play() { return this.a.play(); }
  pause() { this.a.pause(); }
  get paused() { return this.a.paused; }
  get time() { return this.a.currentTime; }
  set time(t) { this.a.currentTime = t; }
  get duration() { return this.a.duration || 0; }
  /** Ask for the file again, past any copy the browser kept (a "not found" from before it existed). */
  reload() {
    this.a.src = this.src + (this.src.includes("?") ? "&" : "?") + "r=" + Date.now();
    this.a.load();
  }
  /** @param {number} v */ setVolume(v) { this.a.volume = v; }
  /** @param {number} r */ setRate(r) { this.a.playbackRate = r; }
}

/** A YouTube video (IFrame API) behind the same interface. */
class YouTubeEngine {
  /** @param {string} id @param {HTMLElement} host @param {() => void} onChange */
  constructor(id, host, onChange) {
    this.p = null; this._paused = true; this._t = 0; this._d = 0; this._pending = null;
    this.onChange = onChange;
    const box = document.createElement("div");
    host.appendChild(box);
    loadYouTube().then((YT) => {
      this.p = new YT.Player(box, {
        videoId: id, width: "100%", height: "100%",
        playerVars: { playsinline: 1, rel: 0, modestbranding: 1 },
        events: {
          onReady: () => { this._d = this.p.getDuration() || 0; onChange(); if (this._pending) this._pending(); },
          onStateChange: (/** @type {any} */ e) => {
            this._paused = e.data !== YT.PlayerState.PLAYING && e.data !== YT.PlayerState.BUFFERING;
            this._d = this.p.getDuration() || this._d;
            onChange(this._paused ? "pause" : "play");
          },
        },
      });
    });
    this.timer = setInterval(() => {
      if (this.p && this.p.getCurrentTime && !this._paused) { this._t = this.p.getCurrentTime(); onChange(); }
    }, 250);
  }
  /** Run now if ready, else once ready. @param {() => void} fn */
  _when(fn) { if (this.p && this.p.playVideo) fn(); else this._pending = fn; }
  play() { this._when(() => this.p.playVideo()); return Promise.resolve(); }
  pause() { this._when(() => this.p.pauseVideo()); }
  get paused() { return this._paused; }
  get time() { return this._t; }
  set time(t) { this._t = t; this._when(() => this.p.seekTo(t, true)); this.onChange(); }
  get duration() { return this._d; }
  /** @param {number} v */ setVolume(v) { this._when(() => this.p.setVolume(Math.round(v * 100))); }
  /** @param {number} r */ setRate(r) { this._when(() => this.p.setPlaybackRate(r)); }
}

class AudioPlayer extends HTMLElement {
  connectedCallback() {
    if (this.engine) return;
    const extras = [...this.children];
    const yt = this.getAttribute("youtube");
    this.clipStart = parseFloat(this.getAttribute("start") || "") || 0;
    this.clipEnd = parseFloat(this.getAttribute("end") || "") || 0;
    this.rate = 1;
    if (this.hasAttribute("big")) this.classList.add("big");

    this.innerHTML = `
      <button type="button" class="pp" aria-label="Play">${icon("play")}</button>
      <span class="t"><b class="now">0:00</b> / <span class="len">0:00</span></span>
      <div class="seek" role="slider" tabindex="0" aria-label="Position"><i></i><b></b></div>
      <div class="vol"><button type="button" aria-label="Volume">${icon("volume")}</button>
        <div class="pop" hidden><input type="range" min="0" max="1" step="0.05" aria-label="Volume"></div></div>
      <div class="speed"><button type="button" aria-label="Speed">1×</button>
        <div class="pop" hidden>${SPEEDS.map((s) => `<button type="button" data-rate="${s}"${s === 1 ? ' class="on"' : ""}>${s}×${s === 1 ? '<span class="muted">normal</span>' : ""}</button>`).join("")}</div></div>`;
    for (const x of extras) { x.classList.add("extra"); this.appendChild(x); }

    const q = (/** @type {string} */ s) => /** @type {HTMLElement} */ (this.querySelector(s));
    this.ppBtn = q(".pp"); this.nowEl = q(".now"); this.lenEl = q(".len");
    this.seekEl = q(".seek"); this.fill = q(".seek i"); this.knob = q(".seek b");
    const volBtn = q(".vol > button"), volPop = q(".vol .pop");
    const volIn = /** @type {HTMLInputElement} */ (q(".vol input"));
    const spBtn = q(".speed > button"), spPop = q(".speed .pop");

    const onChange = (/** @type {any} */ e) => this._sync(typeof e === "string" ? e : e && e.type);
    if (yt) {
      this.videoHost = document.createElement("div");
      this.videoHost.className = "yt-video";
      this.videoHost.hidden = true;
      this.after(this.videoHost);
      this.engine = new YouTubeEngine(yt, this.videoHost, onChange);
      if (this.hasAttribute("video-toggle")) {
        const b = document.createElement("button");
        b.type = "button"; b.className = "link extra"; b.textContent = "Show video";
        b.addEventListener("click", () => {
          const host = /** @type {HTMLElement} */ (this.videoHost);
          host.hidden = !host.hidden;
          b.textContent = host.hidden ? "Show video" : "Hide video";
        });
        this.appendChild(b);
      }
    } else {
      this.engine = new FileEngine(this.getAttribute("src") || "", onChange);
    }

    const vol = savedVolume();
    volIn.value = String(vol);
    this.engine.setVolume(vol);
    this._volIcon(volBtn, vol);

    this.ppBtn.addEventListener("click", () => this.toggle());
    volBtn.addEventListener("click", () => { spPop.hidden = true; volPop.hidden = !volPop.hidden; });
    volIn.addEventListener("input", () => {
      const v = parseFloat(volIn.value);
      localStorage.setItem(VOLUME_KEY, String(v));
      this.engine?.setVolume(v);
      this._volIcon(volBtn, v);
    });
    spBtn.addEventListener("click", () => { volPop.hidden = true; spPop.hidden = !spPop.hidden; });
    spPop.addEventListener("click", (e) => {
      const b = /** @type {HTMLElement} */ (e.target).closest("[data-rate]");
      if (!b) return;
      this.rate = parseFloat(/** @type {HTMLElement} */ (b).dataset.rate || "1");
      this.engine?.setRate(this.rate);
      spBtn.textContent = `${this.rate}×`;
      spPop.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      spPop.hidden = true;
    });
    document.addEventListener("click", (e) => {
      if (!this.contains(/** @type {Node} */ (e.target))) { volPop.hidden = true; spPop.hidden = true; }
    });

    // Seeking: click or drag on the bar; arrow keys move 5 s.
    const seekAt = (/** @type {PointerEvent} */ e) => {
      const r = this.seekEl.getBoundingClientRect();
      const f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
      this.seek(this._from() + f * this._span());
    };
    this.seekEl.addEventListener("pointerdown", (e) => {
      this.seekEl.setPointerCapture(e.pointerId); seekAt(e);
      const move = (/** @type {PointerEvent} */ ev) => seekAt(ev);
      const up = () => { this.seekEl.removeEventListener("pointermove", move); this.seekEl.removeEventListener("pointerup", up); };
      this.seekEl.addEventListener("pointermove", move);
      this.seekEl.addEventListener("pointerup", up);
    });
    this.seekEl.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight") { this.seek(this.currentTime + 5); e.preventDefault(); }
      if (e.key === "ArrowLeft") { this.seek(this.currentTime - 5); e.preventDefault(); }
    });

    // One player at a time.
    window.addEventListener("audio-player:play", (e) => {
      if (/** @type {CustomEvent} */ (e).detail !== this && !this.paused) this.pause();
    });
    if (this.clipStart) this.engine.time = this.clipStart;
    this._sync();
  }

  disconnectedCallback() {
    if (this.engine && "timer" in this.engine) clearInterval(/** @type {any} */ (this.engine).timer);
    this.engine?.pause();
  }

  /** Start of the playable stretch. */ _from() { return this.clipStart; }
  /** Length of the playable stretch. */
  _span() {
    const d = this.engine ? this.engine.duration : 0;
    const end = this.clipEnd && (!d || this.clipEnd < d) ? this.clipEnd : d;
    return Math.max(0.001, end - this.clipStart);
  }

  /** @param {HTMLElement} btn @param {number} v */
  _volIcon(btn, v) { btn.innerHTML = icon(v === 0 ? "mute" : "volume"); }

  /** Redraw after any change. @param {string} [type] */
  _sync(type) {
    if (!this.engine) return;
    const t = this.engine.time, span = this._span();
    if (this.clipEnd && t >= this.clipEnd && !this.engine.paused) { this.engine.pause(); this.engine.time = this.clipStart; }
    const playing = !this.engine.paused;
    this.classList.toggle("playing", playing);
    if (this.ppBtn) {
      this.ppBtn.innerHTML = icon(playing ? "pause" : "play");
      this.ppBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
    }
    const rel = Math.max(0, t - this.clipStart);
    if (this.nowEl) this.nowEl.textContent = clock(rel);
    if (this.lenEl) this.lenEl.textContent = clock(span < 0.01 ? 0 : span);
    const pct = `${Math.min(100, (rel / span) * 100)}%`;
    if (this.fill) this.fill.style.width = pct;
    if (this.knob) this.knob.style.left = pct;
    if (type === "play") this.dispatchEvent(new Event("play"));
    if (type === "pause") this.dispatchEvent(new Event("pause"));
    this.dispatchEvent(new CustomEvent("tick", { detail: { t, duration: this.engine.duration } }));
  }

  play() {
    window.dispatchEvent(new CustomEvent("audio-player:play", { detail: this }));
    if (this.clipEnd && this.engine && this.engine.time >= this.clipEnd) this.engine.time = this.clipStart;
    return this.engine?.play();
  }
  pause() { this.engine?.pause(); }
  reload() { if (this.engine instanceof FileEngine) { this.engine.reload(); this._sync(); } }
  toggle() { if (this.paused) this.play(); else this.pause(); }
  /** @param {number} t seconds from the start of the file */
  seek(t) {
    if (!this.engine) return;
    const d = this.engine.duration || Infinity;
    this.engine.time = Math.min(Math.max(0, t), d);
    this._sync();
  }
  get currentTime() { return this.engine ? this.engine.time : 0; }
  get duration() { return this.engine ? this.engine.duration : 0; }
  get paused() { return this.engine ? this.engine.paused : true; }
}

customElements.define("audio-player", AudioPlayer);
