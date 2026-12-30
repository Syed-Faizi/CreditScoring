"""Accuracy of OCR + LLM on the generated documents, per application field.

python tools/eval_documents.py --samples data/samples --out data/eval/documents.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import get_config  # noqa: E402
from app.services.document_extractor import DocumentExtractor  # noqa: E402
from app.services.ecib_extractor import ECIBExtractor  # noqa: E402
from app.services.llm_client import LLMClient  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--samples", type=Path, default=Path("data/samples"))
    ap.add_argument("--out", type=Path, default=Path("data/eval/documents.json"))
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    cfg = get_config()
    llm = LLMClient(cfg.settings["llm"])
    extractor = DocumentExtractor(llm, ECIBExtractor(llm, cfg.settings["ecib"]["min_confidence"]), cfg.documents)
    folders = sorted(p.parent for p in a.samples.glob("*/truth.json") if p.parent.name != "mismatch")

    def run(folder: Path) -> tuple[Path, dict, float]:
        started = time.time()
        files = {p.stem: [(p.name, p.read_bytes())] for p in folder.glob("*.jpg")}  # eCIB has its own --eval
        return folder, extractor.extract(files).model_dump(mode="json"), time.time() - started

    hits: dict[str, list[bool]] = defaultdict(list)
    wrong, details, seconds = [], [], []
    with ThreadPoolExecutor(a.workers) as pool:
        for folder, got, took in pool.map(run, folders):
            seconds.append(took)
            truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))["application"]
            flags = [f for f in got["flags"] if f != "DOCUMENT_MISSING:ecib"]
            for name, want in truth.items():
                value = got["application"].get(name, {}).get("value")
                ok = value == want
                hits[name].append(ok)
                if not ok:
                    silent = value is not None and not any(f.endswith(":" + name) for f in flags)
                    wrong.append({"set": folder.name, "field": name, "want": want, "got": value, "unflagged": silent})
            details.append({"set": folder.name, "flags": flags, "seconds": round(took, 1),
                            "ocr": {d["document"]: d["ocr_confidence"] for d in got["documents"]}})
    result = {"model": llm.model(), "sets": len(folders), "seconds_per_set": round(sum(seconds) / len(seconds), 1),
              "field_accuracy": {k: round(sum(v) / len(v), 3) for k, v in hits.items()}, "wrong": wrong, "details": details}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "details"} | {"wrong": wrong[:15]}, indent=2))
    print("flags:", {d["set"]: d["flags"] for d in details if d["flags"]})


if __name__ == "__main__":
    main()
