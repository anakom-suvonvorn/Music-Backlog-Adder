"""Caption/title text models for the multi-song verdict: an experiment bench (DETECTOR_ROADMAP
phase 0c). Run with the .venv-train interpreter:

    .venv-train/Scripts/python.exe scripts/caption_lab.py [--no-embed] [--repeats 5]

Compares, on the labelled videos only and always on videos the model didn't learn from:
- rules: the 8 hand-made caption features the verdict uses today (signals.caption_features);
- char: character n-gram TF-IDF + logistic regression (works for Thai/Japanese with no word splitter);
- emb-*: a frozen multilingual sentence encoder (text -> 384 numbers) + logistic regression;
- combinations, and "+weak": extra training rows from links the app resolved (2+ songs = multi,
  1 song = single). Weak rows are only ever TRAINED on, never scored.
Videos with near-identical text share a group, so a repost can't be scored by a model that saw
its twin. Writes data/detector/text_lab/: results.json and oof_text.json (each labelled video's
held-out score per model, for trying them in the verdict).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from scipy import sparse  # noqa: E402
from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

from app.multisong.detector import signals  # noqa: E402

OUT = ROOT / "data" / "detector" / "text_lab"
VIDEO_KINDS = ("ig_reel", "ig_post", "yt_video", "yt_shorts", "yt_music")
ENCODERS = {  # name -> (Hugging Face model, prefix the model expects)
    "minilm": ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", ""),
    "e5": ("intfloat/multilingual-e5-small", "query: "),
}
_THAI = re.compile(r"[฀-๿]")


def real_rows() -> list[dict]:
    """The labelled videos, in detector_train's order and with its labels and text."""
    from scripts import detector_train as dt
    clips = dt.load_clips()
    pos, neg, _pool = dt.split_labelled(clips)
    return [{"id": c["id"], "y": int(c["label"] == "multi"), "text": signals.video_text(c["title"], c["caption"])}
            for c in pos + neg]


def weak_rows(exclude: set[int]) -> list[dict]:
    """Links the app resolved: 2+ songs -> multi, exactly 1 -> single. Biased (a multi-song video
    where only one song was found looks single), so they're an experiment, not ground truth."""
    db = sqlite3.connect(f"file:{ROOT / 'data' / 'backlog.db'}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "select l.id, l.metadata_json, (select count(*) from link_songs ls where ls.link_id = l.id) "
            f"from links l where l.kind in ({','.join('?' * len(VIDEO_KINDS))})", VIDEO_KINDS).fetchall()
    finally:
        db.close()
    out = []
    for lid, meta, n in rows:
        if lid in exclude or n < 1:
            continue
        m = json.loads(meta) if meta else {}
        text = signals.video_text(m.get("title"), m.get("caption") or m.get("description"))
        if text.strip():
            out.append({"id": lid, "y": int(n >= 2), "text": text})
    return out


def group_of(text: str) -> str:
    """Near-identical texts (reposts, the same caption with a different count) share a group."""
    t = re.sub(r"[\d\s#@]+", "", text.lower())
    return hashlib.md5(t.encode("utf-8")).hexdigest()


def no_spaces(texts: list[str]) -> list[str]:
    """Thai is often written without spaces; a copy without them makes the model robust to either."""
    return [t.replace(" ", "") for t in texts if _THAI.search(t)]


# ------------------------------------------------------------------------ models
# Each model: fit(texts, y, w, idx) -> predict(idx) -> probability of multi. `idx` points into the
# shared table of all rows, so embeddings are computed once.

class Bench:
    def __init__(self, rows: list[dict], embeds: dict[str, np.ndarray]):
        self.texts = [r["text"] for r in rows]
        self.rules = StandardScaler().fit_transform(np.array([signals.caption_features(t) for t in self.texts]))
        self.embeds = embeds

    def features(self, kind: str, idx, vec=None):
        parts = []
        for k in kind.split("+"):
            if k == "rules":
                parts.append(sparse.csr_matrix(self.rules[idx]))
            elif k == "char":
                parts.append(vec.transform([self.texts[i] for i in idx]))
            elif k.startswith("emb-"):
                parts.append(sparse.csr_matrix(self.embeds[k[4:]][idx]))
        return sparse.hstack(parts).tocsr()

    def fit_predict(self, kind: str, tr, te, y, w, C: float, augment: bool = False):
        vec = None
        if "char" in kind:
            fit_texts = [self.texts[i] for i in tr]
            if augment:
                fit_texts += no_spaces(fit_texts)
            vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=2, sublinear_tf=True,
                                  max_features=60000).fit(fit_texts)
        X_tr, X_te = self.features(kind, tr, vec), self.features(kind, te, vec)
        clf = LogisticRegression(C=C, class_weight="balanced", max_iter=4000)
        clf.fit(X_tr, y[tr], sample_weight=w[tr])
        return clf.predict_proba(X_te)[:, 1], clf, vec


def choose_C(bench, kind, tr, y, w, groups, augment, real_mask) -> float:
    """Inner cross-validation on the training part only, scored on real rows only."""
    best, best_c = -1.0, 1.0
    inner = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=7)
    tr = np.asarray(tr)
    for C in (0.1, 0.3, 1.0, 3.0, 10.0):
        scores = []
        for a, b in inner.split(tr, y[tr], groups[tr]):
            b = [j for j in tr[b] if real_mask[j]]  # judge on real labels, never on weak ones
            if len(set(y[b])) < 2:
                continue
            p, _, _ = bench.fit_predict(kind, tr[a], np.array(b), y, w, C, augment)
            scores.append(average_precision_score(y[b], p))
        if scores and np.mean(scores) > best:
            best, best_c = float(np.mean(scores)), C
    return best_c


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--no-embed", action="store_true", help="skip the sentence encoders")
    ap.add_argument("--weak-weight", type=float, default=0.3)
    args = ap.parse_args()
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)

    real = real_rows()
    weak = weak_rows({r["id"] for r in real})
    rows = real + weak
    n_real = len(real)
    y = np.array([r["y"] for r in rows])
    groups = np.array([group_of(r["text"]) for r in rows])
    real_mask = np.arange(len(rows)) < n_real
    print(f"labelled videos {n_real} ({int(y[:n_real].sum())} multi), "
          f"{len(set(groups[:n_real]))} distinct text groups; weak rows {len(weak)} ({int(y[n_real:].sum())} with 2+ songs)",
          flush=True)

    embeds: dict[str, np.ndarray] = {}
    if not args.no_embed:
        from sentence_transformers import SentenceTransformer
        for name, (model_id, prefix) in ENCODERS.items():
            cache = OUT / f"emb_{name}.npz"
            ids = np.array([r["id"] for r in rows])
            if cache.exists():
                c = np.load(cache)
                if list(c["ids"]) == list(ids):
                    embeds[name] = c["x"]
                    continue
            # CPU on purpose: the GPU may be busy training the detector.
            enc = SentenceTransformer(model_id, device="cpu")
            enc.max_seq_length = 256
            t1 = time.time()
            embeds[name] = enc.encode([prefix + r["text"] for r in rows], batch_size=32,
                                      normalize_embeddings=True, show_progress_bar=False)
            np.savez(cache, ids=ids, x=embeds[name])
            print(f"encoded {len(rows)} texts with {name} in {time.time() - t1:.0f}s", flush=True)

    bench = Bench(rows, embeds)
    kinds = ["rules", "char", "char+rules"]
    kinds += [f"emb-{e}" for e in embeds] + [f"emb-{e}+rules" for e in embeds]
    # (name, feature kind, use weak rows, Thai no-space augmentation)
    variants = [(k, k, False, False) for k in kinds]
    variants += [("char (no-space aug)", "char", False, True), ("char+rules +weak", "char+rules", True, False)]
    variants += [(f"emb-{e}+rules +weak", f"emb-{e}+rules", True, False) for e in embeds]

    results, oof_text = {}, {}
    for name, kind, use_weak, augment in variants:
        aucs, aps, first = [], [], None
        for rep in range(args.repeats):
            outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=rep)
            oof = np.zeros(n_real)
            w = np.where(real_mask, 1.0, args.weak_weight)
            for tr, te in outer.split(np.zeros(n_real), y[:n_real], groups[:n_real]):
                if use_weak:
                    # Weak rows whose text group is in the test fold would leak its captions.
                    held = set(groups[te])
                    tr = np.concatenate([tr, [j for j in range(n_real, len(rows)) if groups[j] not in held]])
                C = choose_C(bench, kind, tr, y, w, groups, augment, real_mask)
                oof[te], _, _ = bench.fit_predict(kind, tr, te, y, w, C, augment)
            aucs.append(roc_auc_score(y[:n_real], oof))
            aps.append(average_precision_score(y[:n_real], oof))
            if first is None:
                first = oof
        results[name] = {"auc": round(float(np.mean(aucs)), 3), "auc_sd": round(float(np.std(aucs)), 3),
                         "ap": round(float(np.mean(aps)), 3), "ap_sd": round(float(np.std(aps)), 3),
                         "per_repeat_auc": [round(float(a), 3) for a in aucs]}
        oof_text[name] = [round(float(v), 4) for v in first]
        print(f"  {name:28s} AUC {results[name]['auc']:.3f} ±{results[name]['auc_sd']:.3f}   "
              f"AP {results[name]['ap']:.3f} ±{results[name]['ap_sd']:.3f}   ({time.time() - t0:.0f}s)", flush=True)

    # What the character model leans on, fit on all labelled videos (for reading, not scoring).
    _, clf, vec = bench.fit_predict("char", np.arange(n_real), np.arange(n_real), y, np.ones(len(rows)), 1.0)
    names = np.array(vec.get_feature_names_out())
    order = np.argsort(clf.coef_[0])
    leans = {"multi": [names[i] for i in order[::-1][:40]], "single": [names[i] for i in order[:40]]}

    (OUT / "results.json").write_text(json.dumps({
        "run_at": time.strftime("%Y-%m-%d %H:%M"), "n_real": n_real, "n_multi": int(y[:n_real].sum()),
        "n_weak": len(weak), "weak_weight": args.weak_weight, "repeats": args.repeats,
        "results": results, "char_leans": leans}, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "oof_text.json").write_text(json.dumps({"ids": [r["id"] for r in real], "y": [int(v) for v in y[:n_real]],
                                                   "scores": oof_text}), encoding="utf-8")
    print(f"done in {time.time() - t0:.0f}s; wrote {OUT}", flush=True)


if __name__ == "__main__":
    main()
