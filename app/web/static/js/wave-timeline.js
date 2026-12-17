// @ts-check
/** <wave-timeline>: a whole video's audio as a waveform with what is known about it (D44).
 *
 *  <wave-timeline player="p1" editable></wave-timeline>
 *    player    id of the <audio-player> it follows (playhead) and steers (click = listen there)
 *    editable  the labelling page: drag across to mark a song, drag an edge to move it (touching
 *              songs move together), double-click inside to cut / on a change line to join,
 *              right-click to listen from there. Without it, a click just jumps the player.
 *
 *  Set `el.data` (from the page's JSON) to draw. Every field is optional except duration:
 *    duration, energy[]            the waveform (one value 0..1 per bar)
 *    matches[{start,end,title}]    Shazam matches: bars in the top strip
 *    guessCuts[], gapGuess[[a,b]]  the model's suggestion: dashed lines (only before marking)
 *    probs[], probsStep, gapProbs[]  the detector's curves (shown when `curves` is true)
 *    parts[[a,b]], gaps[[a,b]], cuts[]   read-only: a run's parts, no-music stretches, cut lines
 *    clips[{start,end,part,hit,lane}]    read-only: a run's Shazam clips in the top strip
 *  Editable state: `el.sections` (see sections.js); "change" fires after every edit.
 *  Read-only: "clip" fires with detail {index, indices} when the set of clips under the playhead
 *  changes: clips overlap, so `indices` is every one covering it; `index` the first (-1 = none).
 *  Methods: markAt(t) (S key: a song starts / ends here), cutAt(t) (C key). Property: curves.
 */
import { normalize, derive, snap, splitAt, changeNear, nextSong } from "./sections.js";

/** @typedef {import("./sections.js").Section} Section */

// Sizes at a laptop-sized window; multiplied by rem() so the canvas scales with the page (base.css).
const STRIP = 20;        // the top strip for Shazam bars / clips
const LANE = 14;         // per clip lane in read-only mode
/** How big 1rem is now, relative to 16px. */
const rem = () => parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;

class WaveTimeline extends HTMLElement {
  constructor() {
    super();
    /** @type {any} */ this._data = null;
    /** @type {Section[]} */ this._secs = [];
    /** @type {number | null} */ this.open = null;      // S pressed once: a song started here
    /** @type {any} */ this.drag = null;
    this.curves = false;
    this.activeClip = -1;
    /** @type {number[]} every clip under the playhead (clips overlap) */
    this.activeClips = [];
    this.playhead = 0;
  }

  connectedCallback() {
    if (this.canvas) return;
    this.canvas = document.createElement("canvas");
    this.canvas.setAttribute("role", "img");
    this.canvas.setAttribute("aria-label", this.hasAttribute("editable")
      ? "Audio timeline. Drag across a song to mark where it plays." : "Audio timeline. Click to listen from there.");
    this.appendChild(this.canvas);
    this._bindPlayer();
    this._bindPointer();
    new ResizeObserver(() => this.draw()).observe(this);
  }

  /** @returns {any} the <audio-player> this follows */
  get player() { return document.getElementById(this.getAttribute("player") || ""); }

  _bindPlayer() {
    const p = this.player;
    if (!p) return;
    p.addEventListener("tick", (/** @type {any} */ e) => {
      this.playhead = e.detail.t;
      if (!this.hasAttribute("editable")) this._updateClip();
      this.draw();
    });
  }

  set data(d) { this._data = d; this.draw(); }
  get data() { return this._data; }
  get duration() { return (this._data && this._data.duration) || 0; }

  get sections() { return this._secs; }
  set sections(list) {
    this._secs = normalize(list);
    this.dispatchEvent(new CustomEvent("change", { detail: this._secs }));
    this.draw();
  }

  /** S key: start a song at t, or end the one started. */
  markAt(/** @type {number} */ t) {
    if (!this._data) return;
    if (this.open === null) { this.open = t; this.dispatchEvent(new CustomEvent("change", { detail: this._secs })); this.draw(); return; }
    const a = this.open; this.open = null;
    const d = this.duration;
    this.sections = this._secs.concat([{ start: snap(Math.min(a, t), this._secs, d), end: snap(Math.max(a, t), this._secs, d), song: nextSong(this._secs) }]);
  }

  /** C key: cut the song under t in two. */
  cutAt(/** @type {number} */ t) {
    const next = splitAt(this._secs, t);
    if (next) this.sections = next;
  }

  // ---- drawing ------------------------------------------------------------------------------

  /** @param {string} name */
  _css(name) { return getComputedStyle(this).getPropertyValue(name).trim(); }
  /** @param {number} n */
  _song(n) { return this._css(`--song-${((n - 1) % 8) + 1}`); }

  _top() {
    const D = this._data;
    if (D && D.clips && D.clips.length) return (6 + LANE * (1 + Math.max(0, ...D.clips.map((/** @type {any} */ c) => c.lane || 0)))) * rem();
    return STRIP * rem();
  }

  draw() {
    const D = this._data, cv = this.canvas;
    if (!D || !cv || !D.duration) return;
    const W = this.clientWidth, H = Math.round(parseInt(this.getAttribute("height") || "150", 10) * rem());
    const dpr = window.devicePixelRatio || 1;
    cv.width = W * dpr; cv.height = H * dpr; cv.style.height = `${H}px`;
    const c = /** @type {CanvasRenderingContext2D} */ (cv.getContext("2d"));
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, W, H);
    const x = (/** @type {number} */ t) => (t / D.duration) * W;
    const top = this._top(), mid = (top + H) / 2;
    const band = (/** @type {number} */ a, /** @type {number} */ b, /** @type {string} */ col, alpha = 1) => {
      c.globalAlpha = alpha; c.fillStyle = col; c.fillRect(x(a), top, Math.max(1, x(b) - x(a)), H - top); c.globalAlpha = 1;
    };
    c.fillStyle = this._css("--raised"); c.fillRect(0, 0, W, top);

    // Areas: a run's parts + gaps (read-only), or the songs being marked (editable).
    const editable = this.hasAttribute("editable");
    if (!editable) {
      (D.parts || []).forEach((/** @type {number[]} */ p, /** @type {number} */ i) => {
        band(p[0], p[1], this._song(i + 1), 0.28);
        this._label(c, String(i + 1), x(p[0]) + 5, top + 14 * rem(), this._song(i + 1));
      });
      (D.gaps || []).forEach((/** @type {number[]} */ g) => band(g[0], g[1], this._css("--line"), 0.9));
    } else {
      const shown = this._secs.slice();
      if (this.drag && this.drag.make) shown.push({ start: Math.min(this.drag.a, this.drag.b), end: Math.max(this.drag.a, this.drag.b), song: this.drag.song });
      if (this.open !== null) shown.push({ start: this.open, end: Math.max(this.open, this.playhead), song: nextSong(this._secs) });
      for (const s of shown) {
        band(s.start, s.end, this._song(s.song), 0.28);
        this._label(c, String(s.song), x(s.start) + 5, top + 14 * rem(), this._song(s.song));
      }
      if (this._secs.length) derive(this._secs, D.duration).gaps.forEach((g) => band(g[0], g[1], this._css("--line"), 0.9));
    }

    // The waveform.
    const e = D.energy || [], bw = W / Math.max(1, e.length);
    c.fillStyle = this._css("--muted"); c.globalAlpha = 0.55;
    e.forEach((/** @type {number} */ v, /** @type {number} */ i) => {
      const h = Math.max(1, v * (H - top - 16));
      c.fillRect(i * bw, mid - h / 2, Math.max(1, bw - 0.6), h);
    });
    c.globalAlpha = 1;

    if (this.curves) this._drawCurves(c, W, H, top);

    // Lines: the model's guess (dashed, before marking), song changes / a run's cuts (solid).
    const line = (/** @type {number} */ t, /** @type {string} */ col, w = 2, dash = /** @type {number[]} */ ([])) => {
      c.strokeStyle = col; c.lineWidth = w; c.setLineDash(dash);
      c.beginPath(); c.moveTo(x(t), top); c.lineTo(x(t), H); c.stroke(); c.setLineDash([]); c.lineWidth = 1;
    };
    if (editable && !this._secs.length) (D.guessCuts || []).forEach((/** @type {number} */ t) => line(t, this._css("--warn"), 1.5, [4, 3]));
    const changes = editable ? derive(this._secs, D.duration).cuts : (D.cuts || []);
    changes.forEach((t) => line(t, this._css("--text")));

    // Top strip: Shazam matches (editable) or the run's clips in lanes (read-only).
    if (D.clips && D.clips.length) this._drawClips(c, x);
    else (D.matches || []).forEach((/** @type {any} */ m) => {
      c.fillStyle = this._css("--accent"); c.globalAlpha = 0.75;
      this._round(c, x(m.start) + 1, 5 * rem(), Math.max(3, x(m.end) - x(m.start) - 2), 9 * rem(), 3); c.fill(); c.globalAlpha = 1;
    });

    // Playhead.
    c.fillStyle = this._css("--accent");
    c.fillRect(Math.round(x(this.playhead)) - 1, 0, 2, H);
  }

  /** @param {CanvasRenderingContext2D} c @param {(t: number) => number} x */
  _drawClips(c, x) {
    const D = this._data;
    D.clips.forEach((/** @type {any} */ k, /** @type {number} */ i) => {
      const r = rem(), y = (4 + LANE * (k.lane || 0)) * r, w = Math.max(6, x(k.end) - x(k.start) - 2), col = this._song((k.part || 0) + 1);
      this._round(c, x(k.start) + 1, y, w, (LANE - 3) * r, 3);
      if (k.hit) { c.fillStyle = col; c.fill(); }
      else { c.setLineDash([3, 2]); c.strokeStyle = this._css("--muted"); c.stroke(); c.setLineDash([]); }
      if (this.activeClips.includes(i)) { c.lineWidth = 2; c.strokeStyle = this._css("--text"); c.stroke(); c.lineWidth = 1; }
      c.font = `700 ${Math.round(9 * r)}px Manrope, system-ui, sans-serif`;
      c.fillStyle = k.hit ? this._css("--panel") : this._css("--muted");
      c.fillText(String(i + 1), x(k.start) + 4, y + 9 * r);
    });
  }

  /** The detector's curves: chance of a song change (line), chance of no music (filled). */
  _drawCurves(/** @type {CanvasRenderingContext2D} */ c, /** @type {number} */ W, /** @type {number} */ H, /** @type {number} */ top) {
    const D = this._data, y = (/** @type {number} */ v) => H - v * (H - top - 2);
    const nm = D.gapProbs || [];
    if (nm.length) {
      c.fillStyle = this._css("--curve-nomusic"); c.globalAlpha = 0.3; c.beginPath(); c.moveTo(0, H);
      nm.forEach((/** @type {number} */ v, /** @type {number} */ i) => {
        c.lineTo((i / D.duration) * W, y(v)); c.lineTo(Math.min(W, ((i + 1) / D.duration) * W), y(v));
      });
      c.lineTo(Math.min(W, (nm.length / D.duration) * W), H); c.closePath(); c.fill(); c.globalAlpha = 1;
    }
    const pr = D.probs || [], st = D.probsStep || 0.25;
    if (pr.length) {
      c.strokeStyle = this._css("--warn"); c.lineWidth = 1.5; c.beginPath();
      pr.forEach((/** @type {number} */ v, /** @type {number} */ i) => {
        const px = Math.min(W, ((i * st) / D.duration) * W);
        if (i) c.lineTo(px, y(v)); else c.moveTo(px, y(v));
      });
      c.stroke(); c.lineWidth = 1;
    }
  }

  /** @param {CanvasRenderingContext2D} c @param {string} s @param {number} x @param {number} y @param {string} col */
  _label(c, s, x, y, col) { c.font = `700 ${Math.round(12 * rem())}px Manrope, system-ui, sans-serif`; c.fillStyle = col; c.fillText(s, x, y); }

  /** @param {CanvasRenderingContext2D} c @param {number} x @param {number} y @param {number} w @param {number} h @param {number} r */
  _round(c, x, y, w, h, r) { c.beginPath(); c.roundRect(x, y, w, h, r); }

  _updateClip() {
    const clips = (this._data && this._data.clips) || [];
    const t = this.playhead;
    /** @type {number[]} */
    const on = [];
    clips.forEach((/** @type {any} */ k, /** @type {number} */ i) => { if (t >= k.start && t < k.end) on.push(i); });
    if (on.join() !== this.activeClips.join()) {
      this.activeClips = on;
      this.activeClip = on.length ? on[0] : -1;
      this.dispatchEvent(new CustomEvent("clip", { detail: { index: this.activeClip, indices: on } }));
    }
  }

  // ---- pointer ------------------------------------------------------------------------------

  /** @param {MouseEvent} ev */
  _timeAt(ev) {
    const r = this.canvas.getBoundingClientRect();
    return Math.max(0, Math.min(this.duration, ((ev.clientX - r.left) / r.width) * this.duration));
  }

  /** Every section edge at the nearest edge's time (so touching songs move together). @param {MouseEvent} ev */
  _edgeAt(ev) {
    const tol = (this.duration / this.canvas.clientWidth) * 6, t = this._timeAt(ev);
    let best = null, bd = tol;
    for (const s of this._secs) for (const w of /** @type {const} */ (["start", "end"])) {
      const d = Math.abs(t - s[w]); if (d <= bd) { bd = d; best = s[w]; }
    }
    if (best === null) return null;
    /** @type {{s: Section, which: "start" | "end"}[]} */
    const hits = [];
    for (const s of this._secs) for (const w of /** @type {const} */ (["start", "end"])) if (Math.abs(s[w] - best) < 0.05) hits.push({ s, which: w });
    return hits;
  }

  _listen(/** @type {number} */ t) { const p = this.player; if (p) { p.seek(t); p.play(); } }

  _bindPointer() {
    const cv = this.canvas;
    cv.addEventListener("pointerdown", (ev) => {
      if (!this._data || ev.button !== 0) return;
      if (!this.hasAttribute("editable")) { this._listen(this._timeAt(ev)); return; }
      cv.setPointerCapture(ev.pointerId);
      const edge = this._edgeAt(ev);
      this.drag = edge ? { edge, x: ev.clientX }
        : { make: true, a: this._timeAt(ev), b: this._timeAt(ev), x: ev.clientX, song: nextSong(this._secs) };
    });
    cv.addEventListener("pointermove", (ev) => {
      if (!this._data || !this.hasAttribute("editable")) return;
      if (!this.drag) { cv.style.cursor = this._edgeAt(ev) ? "ew-resize" : "crosshair"; return; }
      if (this.drag.edge) for (const h of this.drag.edge) h.s[h.which] = this._timeAt(ev);
      else this.drag.b = this._timeAt(ev);
      this.draw();
    });
    cv.addEventListener("pointerup", (ev) => {
      const d = this.drag;
      if (!d) return;
      this.drag = null;
      const dur = this.duration;
      if (d.edge) {
        const moved = d.edge.map((/** @type {any} */ h) => h.s);
        const to = snap(d.edge[0].s[d.edge[0].which], this._secs, dur, moved);
        for (const h of d.edge) {
          h.s[h.which] = to;
          if (h.s.end < h.s.start) { const t = h.s.start; h.s.start = h.s.end; h.s.end = t; }
        }
        this.sections = this._secs;
        return;
      }
      d.b = this._timeAt(ev);
      if (Math.abs(ev.clientX - d.x) < 5) { this._listen(d.b); this.draw(); return; }
      this.sections = this._secs.concat([{ start: snap(Math.min(d.a, d.b), this._secs, dur), end: snap(Math.max(d.a, d.b), this._secs, dur), song: d.song }]);
    });
    cv.addEventListener("pointercancel", () => { this.drag = null; this.draw(); });
    cv.addEventListener("dblclick", (ev) => {
      if (!this._data || !this.hasAttribute("editable")) return;
      const t = this._timeAt(ev), tol = (this.duration / cv.clientWidth) * 6;
      const pair = changeNear(this._secs, t, tol);
      if (pair) { pair[1].song = pair[0].song; this.sections = this._secs; return; }
      this.cutAt(snap(t, this._secs, this.duration));
    });
    cv.addEventListener("contextmenu", (ev) => {
      if (!this.hasAttribute("editable")) return;
      ev.preventDefault(); this._listen(this._timeAt(ev));
    });
  }
}

customElements.define("wave-timeline", WaveTimeline);
