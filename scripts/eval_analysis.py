"""Opt-in paid benchmark. Run as a separate process, up to 10 outbound model calls."""
import argparse
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx
from benchmark_search import run

ROOT = Path(__file__).resolve().parents[1]


def evaluate(api, headers, output):
    from config import settings
    cases = Path(__file__).with_name("analysis_cases.json")
    budget = 10
    send = httpx.Client.post

    def limited(client, url, **kwargs):
        nonlocal budget
        if url != settings.OPENAI_API_BASE.rstrip("/") + "/chat/completions" or not budget:
            raise RuntimeError("Model request not permitted or budget exhausted")
        budget -= 1
        return send(client, url, **kwargs)

    output.parent.mkdir(exist_ok=True, parents=True)
    with output.open("x", encoding="utf8") as stream:
        for title, requirement, _ in json.loads(cases.read_text(encoding="utf8"))[:10]:
            if not budget:
                break
            start = time.perf_counter()
            with patch.object(httpx.Client, "post", limited):
                res = api.request("POST", "/api/analysis", headers=headers,
                                  data=dict(project="模拟项目", title=title, requirement=requirement))
            uid = res.raise_for_status().json()["id"]
            row = api.get("/api/analysis/" + uid, headers=headers).raise_for_status().json()
            result = {k: row[k] for k in ("title", "status", "model", "points", "totals", "questions")}
            result["sources"] = {item["key"]: item["source"] for item in row["evidence"]}
            result["seconds"] = round(time.perf_counter()-start, 2)
            result["calls_so_far"] = 10 - budget
            print(title, row["status"], len(row["points"]), result["seconds"], 10-budget, flush=True)
            stream.write(json.dumps(result, ensure_ascii=False) + "\n")
            stream.flush()
            if row["status"] != "ready":
                print("Failed at", row["error"].split(" · ")[0])
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--allow-paid", action="store_true", required=True)
    args = parser.parse_args()
    args.root = ROOT
    args.folder = ROOT.parents[1] / "功能点知识文件"
    with tempfile.TemporaryDirectory() as folder:
        run(args, folder, evaluate)
