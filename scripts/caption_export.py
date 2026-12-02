"""Export the caption sentence encoder (intfloat/multilingual-e5-small) to int8 ONNX for the app.

    .venv-train/Scripts/python.exe scripts/caption_export.py [--fp32]

Writes data/detector/caption/encoder.onnx + tokenizer.json (the app reads them with onnxruntime +
tokenizers, app/multisong/detector/caption.py). Then checks the export: every caption text the
caption model trains on is embedded both by sentence-transformers (the reference, what phase 0
measured) and by the app's own `caption.embed`, and the cosine between the two is reported. The
export is only good if they agree (min cosine well above 0.95; mean ~0.99+).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from app.multisong.detector import caption  # noqa: E402

MODEL_ID = "intfloat/multilingual-e5-small"


def export(fp32_path: Path) -> None:
    import torch
    from transformers import AutoModel
    m = AutoModel.from_pretrained(MODEL_ID).eval()

    class Hidden(torch.nn.Module):  # only the token vectors; pooling happens in numpy (caption.embed)
        def __init__(self, inner):
            super().__init__()
            self.inner = inner

        def forward(self, input_ids, attention_mask):
            return self.inner(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state

    ids = torch.ones((2, 16), dtype=torch.long)
    mask = torch.ones((2, 16), dtype=torch.long)
    torch.onnx.export(Hidden(m), (ids, mask), str(fp32_path), input_names=["input_ids", "attention_mask"],
                      output_names=["hidden"], opset_version=17, dynamo=False,
                      dynamic_axes={"input_ids": {0: "b", 1: "t"}, "attention_mask": {0: "b", 1: "t"},
                                    "hidden": {0: "b", 1: "t"}})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fp32", action="store_true", help="ship the full-precision model (~470 MB) instead of int8")
    ap.add_argument("--check-only", action="store_true", help="skip the export, only run the check")
    args = ap.parse_args()
    t0 = time.time()
    out = caption.CAPTION_DIR
    out.mkdir(parents=True, exist_ok=True)
    fp32 = out / "_encoder_fp32.onnx"
    if not args.check_only:
        if fp32.exists():  # left by an earlier run that failed later (e.g. a full temp drive)
            print(f"reusing {fp32.name}", flush=True)
        else:
            export(fp32)
            print(f"exported fp32 ({fp32.stat().st_size / 1e6:.0f} MB, {time.time() - t0:.0f}s)", flush=True)
        # The quantizer writes a full-size temp copy; keep it next to the model, not on the system drive.
        import tempfile
        tempfile.tempdir = str(out)
        if args.fp32:
            shutil.move(fp32, caption.ENCODER)
        else:
            from onnxruntime.quantization import QuantType, quantize_dynamic
            quantize_dynamic(str(fp32), str(caption.ENCODER), weight_type=QuantType.QInt8)
            fp32.unlink()
        from huggingface_hub import hf_hub_download
        shutil.copy(hf_hub_download(MODEL_ID, "tokenizer.json"), caption.TOKENIZER)
        print(f"wrote {caption.ENCODER.name} ({caption.ENCODER.stat().st_size / 1e6:.0f} MB) + tokenizer.json", flush=True)

    # Check against the reference on the real caption texts.
    from scripts import caption_lab
    real = caption_lab.real_rows()
    rows = real + caption_lab.weak_rows({r["id"] for r in real})
    texts = [r["text"] for r in rows]
    from sentence_transformers import SentenceTransformer
    st = SentenceTransformer(MODEL_ID, device="cpu")
    st.max_seq_length = caption.MAX_TOKENS
    t1 = time.time()
    ref = st.encode([caption.PREFIX + t for t in texts], batch_size=32, normalize_embeddings=True,
                    show_progress_bar=False)
    t2 = time.time()
    got = caption.embed(texts, threads=4)
    t3 = time.time()
    cos = (ref * got).sum(1)
    worst = np.argsort(cos)[:3]
    report = {"texts": len(texts), "cos_mean": round(float(cos.mean()), 5), "cos_min": round(float(cos.min()), 5),
              "cos_p1": round(float(np.percentile(cos, 1)), 5), "below_0.98": int((cos < 0.98).sum()),
              "ref_seconds": round(t2 - t1, 1), "app_seconds": round(t3 - t2, 1),
              "encoder_mb": round(caption.ENCODER.stat().st_size / 1e6, 1),
              "int8": not args.fp32, "worst_lengths": [len(texts[i]) for i in worst]}
    (out / "export_check.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
