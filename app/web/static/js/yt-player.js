// @ts-check
/**
 * <yt-player video="VIDEO_ID"></yt-player>  (Review, Figma 33:5 + frame J)
 *
 * A compact play row (play/pause, progress you can click, time, "Show video") for a YouTube video,
 * plus the video itself, hidden until "Show video". Both are ONE player (YouTube's IFrame API), so
 * it keeps playing when you open or close the video. Only one player plays at a time on the page.
 * The YouTube player loads on the first press of Play or Show video, so a page with many songs
 * doesn't load many players up front.
 */

/** @type {Promise<any> | null} */
let apiReady = null;
function loadApi() {
  if (!apiReady) {
    apiReady = new Promise((resolve) => {
      const w = /** @type {any} */ (window);
      if (w.YT && w.YT.Player) return resolve(w.YT);
      const prev = w.onYouTubeIframeAPIReady;
      w.onYouTubeIframeAPIReady = () => { if (prev) prev(); resolve(w.YT); };
      const s = document.createElement("script");
      s.src = "https://www.youtube.com/iframe_api";
      document.head.appendChild(s);
    });
  }
  return apiReady;
}

/** @type {Set<YtPlayer>} */
const all = new Set();
const clock = (/** @type {number} */ t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

class YtPlayer extends HTMLElement {
  connectedCallback() {
    if (this.dataset.ready) return;
    this.dataset.ready = "1";
    all.add(this);
    this.innerHTML = `<div class="yt-row">
        <button type="button" class="yt-play" aria-label="Play"><svg viewBox="0 0 16 16"><path d="M4 2.5v11l9-5.5z"/></svg></button>
        <div class="yt-bar"><i></i></div>
        <span class="yt-time mono">0:00</span>
        <button type="button" class="link muted-link yt-show">Show video</button>
      </div>
      <div class="yt-video"><div class="yt-slot"></div></div>`;
    this.btn = /** @type {HTMLButtonElement} */ (this.querySelector(".yt-play"));
    this.fill = /** @type {HTMLElement} */ (this.querySelector(".yt-bar i"));
    this.time = /** @type {HTMLElement} */ (this.querySelector(".yt-time"));
    this.btn.addEventListener("click", () => this.toggle());
    this.querySelector(".yt-show")?.addEventListener("click", (e) => {
      const open = this.classList.toggle("open");
      /** @type {HTMLElement} */ (e.currentTarget).textContent = open ? "Hide video" : "Show video";
      this.ensure();
    });
    this.querySelector(".yt-bar")?.addEventListener("click", async (e) => {
      const p = await this.ensure(), d = p.getDuration?.() || 0;
      const r = /** @type {HTMLElement} */ (e.currentTarget).getBoundingClientRect();
      if (d) p.seekTo(d * ((/** @type {MouseEvent} */ (e).clientX - r.left) / r.width), true);
    });
  }

  disconnectedCallback() { all.delete(this); clearInterval(this.tick); }

  /** Creates the YouTube player the first time it's needed. @returns {Promise<any>} */
  ensure() {
    if (!this.ready) {
      this.ready = loadApi().then((YT) => new Promise((resolve) => {
        const p = new YT.Player(/** @type {HTMLElement} */ (this.querySelector(".yt-slot")), {
          videoId: this.getAttribute("video"), width: "100%", height: "100%",
          playerVars: { playsinline: 1, rel: 0, modestbranding: 1 },
          events: {
            onReady: () => resolve(p),
            onStateChange: (/** @type {any} */ ev) => this.state(ev.data),
          },
        });
      }));
    }
    return this.ready;
  }

  async toggle() {
    const p = await this.ensure();
    if (p.getPlayerState() === 1) p.pauseVideo(); else p.playVideo();
  }

  /** @param {number} st YouTube's state: 1 playing, 2 paused, 0 ended */
  state(st) {
    const playing = st === 1;
    this.classList.toggle("playing", playing);
    /** @type {HTMLButtonElement} */ (this.btn).innerHTML = playing
      ? '<svg viewBox="0 0 16 16"><path d="M4 2.5h3v11H4zm5 0h3v11H9z"/></svg>' : '<svg viewBox="0 0 16 16"><path d="M4 2.5v11l9-5.5z"/></svg>';
    clearInterval(this.tick);
    if (playing) {
      for (const other of all) if (other !== this && other.classList.contains("playing")) other.pause();
      this.tick = window.setInterval(() => this.progress(), 400);
    }
    this.progress();
  }

  /** Does nothing if it was never started, so closing a panel doesn't load a player. */
  async pause() { if (this.ready) (await this.ready).pauseVideo(); }

  async progress() {
    const p = await this.ensure(), t = p.getCurrentTime?.() || 0, d = p.getDuration?.() || 0;
    /** @type {HTMLElement} */ (this.fill).style.width = d ? (100 * t / d) + "%" : "0";
    /** @type {HTMLElement} */ (this.time).textContent = d ? `${clock(t)} / ${clock(d)}` : clock(t);
  }
}
customElements.define("yt-player", YtPlayer);
