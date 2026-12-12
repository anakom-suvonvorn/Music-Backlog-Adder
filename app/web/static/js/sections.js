// @ts-check
/** The rules for songs marked on a timeline (labelling page). Plain functions, no drawing:
 *  <wave-timeline> draws and edits with them, the page shows their summary.
 *  The server applies the same rules when it saves (signals.sections_to_labels), so keep the
 *  two in step: TOUCH_S below is the same number there.
 *
 *  A section is {start, end, song}: seconds, and which song it is (1, 2, ...). Two sections with
 *  the same song number are one song that comes back after a break.
 */

/** @typedef {{start: number, end: number, song: number}} Section */

/** Songs closer than this (seconds) meet at one change; further apart, the gap is no music. */
export const TOUCH_S = 3;

/** The next unused song number. @param {Section[]} secs */
export function nextSong(secs) {
  return secs.reduce((m, s) => Math.max(m, s.song), 0) + 1;
}

/**
 * Clean a list: drop slivers under half a second, merge overlapping parts of the same song,
 * sort by time, and renumber songs in the order they first play (so edits never leave
 * "Song 18" in the middle).
 * @param {Section[]} list @returns {Section[]}
 */
export function normalize(list) {
  /** @type {Record<number, Section[]>} */
  const bySong = {};
  for (const s of list) {
    if (s.end - s.start < 0.5) continue;
    (bySong[s.song] = bySong[s.song] || []).push({ ...s });
  }
  /** @type {Section[]} */
  let out = [];
  for (const arr of Object.values(bySong)) {
    arr.sort((a, b) => a.start - b.start);
    /** @type {Section[]} */
    const merged = [];
    for (const s of arr) {
      const last = merged[merged.length - 1];
      if (last && s.start <= last.end) last.end = Math.max(last.end, s.end);
      else merged.push(s);
    }
    out = out.concat(merged);
  }
  out.sort((a, b) => a.start - b.start);
  /** @type {Record<number, number>} */
  const order = {};
  let n = 0;
  for (const s of out) if (!(s.song in order)) order[s.song] = ++n;
  for (const s of out) s.song = order[s.song];
  return out;
}

/**
 * What the server will work out: song changes, no-music stretches, number of songs.
 * @param {Section[]} secs @param {number} duration
 * @returns {{cuts: number[], gaps: [number, number][], songs: number}}
 */
export function derive(secs, duration) {
  const s = secs.slice().sort((a, b) => a.start - b.start);
  /** @type {number[]} */ const cuts = [];
  /** @type {[number, number][]} */ const gaps = [];
  for (let i = 1; i < s.length; i++) {
    const a = s[i - 1], b = s[i];
    if (a.song === b.song) continue;
    if (b.start - a.end <= TOUCH_S) cuts.push((a.end + b.start) / 2);
    else cuts.push(a.end, b.start);
  }
  let at = 0;
  for (const x of s) {
    if (x.start > at) gaps.push([at, x.start]);
    at = Math.max(at, x.end);
  }
  if (s.length && duration > at) gaps.push([at, duration]);
  return { cuts, gaps, songs: new Set(s.map((x) => x.song)).size };
}

/**
 * Hand marks land a little off. Within a second of the video's ends or of another section's
 * edge they mean exactly there; otherwise a stray half-second would count as no music.
 * @param {number} t @param {Section[]} secs @param {number} duration @param {Section[]} [skip]
 */
export function snap(t, secs, duration, skip = []) {
  if (t < 1) return 0;
  if (duration - t < 1) return duration;
  for (const s of secs) {
    if (skip.includes(s)) continue;
    for (const e of [s.start, s.end]) if (Math.abs(t - e) < 1) return e;
  }
  return t;
}

/** Cut the section under t in two (the second half becomes a new song). Null if none.
 * @param {Section[]} secs @param {number} t @returns {Section[] | null} */
export function splitAt(secs, t) {
  const s = secs.find((x) => x.start + 0.5 < t && t < x.end - 0.5);
  if (!s) return null;
  return secs.filter((x) => x !== s).concat([
    { start: s.start, end: t, song: s.song }, { start: t, end: s.end, song: nextSong(secs) }]);
}

/**
 * The song-change line within `tol` seconds of t, as the pair of sections either side of it.
 * @param {Section[]} secs @param {number} t @param {number} tol @returns {[Section, Section] | null}
 */
export function changeNear(secs, t, tol) {
  const s = secs.slice().sort((a, b) => a.start - b.start);
  for (let i = 1; i < s.length; i++) {
    const a = s[i - 1], b = s[i];
    if (a.song === b.song) continue;
    const lines = b.start - a.end <= TOUCH_S ? [(a.end + b.start) / 2] : [a.end, b.start];
    if (lines.some((x) => Math.abs(x - t) <= tol)) return [a, b];
  }
  return null;
}

/**
 * Exactly what the model's lines show: one song between each pair of cuts, minus the no-music
 * stretches it suggests.
 * @param {number[]} cuts @param {[number, number][]} gapGuess @param {number} duration
 */
export function fromModel(cuts, gapGuess, duration) {
  const edges = [0, ...cuts, duration];
  /** @type {Section[]} */
  let parts = [];
  for (let i = 1; i < edges.length; i++) parts.push({ start: edges[i - 1], end: edges[i], song: i });
  for (const g of gapGuess) {
    parts = parts.flatMap((s) => {
      if (g[1] <= s.start || g[0] >= s.end) return [s];
      return [{ ...s, end: g[0] }, { ...s, start: g[1] }].filter((p) => p.end - p.start >= 0.5);
    });
  }
  return parts;
}

/**
 * One part per song Shazam matched. Each match covers a 10 s clip and neighbours overlap,
 * so where two different songs overlap the change goes halfway.
 * @param {{start: number, end: number, title?: string}[]} matches @param {number} duration
 */
export function fromShazam(matches, duration) {
  /** @type {Record<string, number>} */
  const ids = {};
  let n = 0;
  const parts = matches.map((g) => {
    const k = (g.title || "").toLowerCase();
    if (!ids[k]) ids[k] = ++n;
    return { start: g.start, end: Math.min(g.end, duration), song: ids[k] };
  }).sort((p, q) => p.start - q.start);
  for (let i = 1; i < parts.length; i++) {
    const p = parts[i - 1], q = parts[i];
    if (q.start < p.end && p.song !== q.song) { const mid = (q.start + p.end) / 2; p.end = mid; q.start = mid; }
  }
  return parts;
}
