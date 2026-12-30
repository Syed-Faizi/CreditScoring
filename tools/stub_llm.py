"""Offline stand-in for the LLM server: python tools/stub_llm.py --port 1235

Use it with LLM_PROVIDER=stub. It looks answers up in the ground-truth JSONs, so it proves the plumbing only.
Extraction accuracy measured against it is meaningless.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import uvicorn
import yaml
from fastapi import FastAPI

app = FastAPI()
FOLDER = Path("data/ecib")


@app.get("/v1/models")
def models() -> dict:
    return {"data": [{"id": "stub-llm"}]}


def samples() -> dict[str, dict]:
    found = (json.loads(p.read_text(encoding="utf-8")) for p in Path("data/samples").glob("*/truth.json"))
    return {t["application"]["cnic"]: t for t in found}


def document_answer(user: str) -> str:
    specs = yaml.safe_load(Path("config/documents.yaml").read_text(encoding="utf-8"))["documents"]
    truth = next(t for c, t in samples().items() if c in user)["application"]
    out = {}
    for key in re.findall(r"JSON key: (\w+)", user):
        section = user.split(f"JSON key: {key}\n")[1].split(">>>")[0]
        out[key] = {n: truth.get(f.get("application_field")) for n, f in specs[key]["fields"].items()}
        printed = re.search(r"\d{5}-\d{7}-\d", section)
        out[key]["cnic"] = printed.group() if printed else None
    return json.dumps(out)


def answer(messages: list[dict]) -> str:
    user = messages[1]["content"]
    if "**** " in user and "JSON key: " in user:
        return document_answer(user)
    if "<report>" not in user:
        d = json.loads(user)
        dbr = d.get("debt_burden_ratio")
        if dbr is None:
            return f"{d['decision_meaning']} Requested: {d['requested_amount']}. Stopped at the {d['process_stopped_at']}."
        return (f"{d['decision_meaning']} Requested: {d['requested_amount']}. "
                f"Debt burden ratio is {dbr['before']} before the loan, against a cap of {dbr['cap']}.")
    cnic = re.search(r"\d{5}-\d{7}-\d", user)
    for path in FOLDER.glob("*.json"):
        if cnic and json.loads(path.read_text(encoding="utf-8"))["cnic"] == cnic.group():
            return path.read_text(encoding="utf-8")
    if cnic and cnic.group() in samples():
        return json.dumps(samples()[cnic.group()]["ecib"])
    return "{}"


@app.post("/v1/chat/completions")
def chat(body: dict) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": answer(body["messages"])}}]}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=1235)
    uvicorn.run(app, host="127.0.0.1", port=p.parse_args().port, log_level="warning")
