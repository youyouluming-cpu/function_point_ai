"""Live integration benchmark using a disposable Milvus collection and temp SQLite."""
import argparse
import csv
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4


def run(args, folder, evaluate=None):
    os.environ.update(FP_DATA_DIR=folder, HF_HUB_OFFLINE="1")
    if evaluate is None:
        os.environ["OPENAI_API_KEY"] = ""
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    sys.path.insert(0, str(args.root.resolve()))
    from main import app
    from fastapi.testclient import TestClient
    from pymilvus import MilvusClient
    from utils import milvus_utils as mv
    from eval_retrieval import CASES
    name = "fp_eval_" + uuid4().hex
    admin = MilvusClient(uri=mv.MILVUS_URL, timeout=8)
    if admin.has_collection(name, timeout=10):
        raise RuntimeError("Temporary collection already exists")
    mv.COLLECTION = name
    print("Temporary collection", name, flush=True)
    try:
        with TestClient(app) as api:
            headers = {"Authorization": "Bearer " + app.state.role_keys["PMO"]}
            start = time.perf_counter()
            references = []
            for i, source in enumerate(sorted(args.folder.glob("*.md"))):
                body = dict(name=f"eval{i}", scope="test", version="v1", effective="2020-01-01")
                response = api.post("/api/rules", headers=headers, data=body,
                                    files={"file": (f"eval{i}.md", source.read_bytes())})
                path = "/api/rules/" + response.raise_for_status().json()["id"]
                detail = api.get(path, headers=headers).raise_for_status().json()
                if detail["status"] != "ready":
                    raise RuntimeError(detail["error"])
                references.extend(c["source"] for c in detail["chunks"])
                api.post(path + "/publish", headers=headers).raise_for_status()
                print("published", i, len(detail["chunks"]), round(time.perf_counter()-start, 2))
            if evaluate:
                return evaluate(api, headers, args.output)
            targets = []
            for _, label in CASES:
                target, = [s for s in references if label in s.split(" / ")[-1]]
                targets.append(target)

            def search(index):
                query = CASES[index][0]
                start = time.perf_counter()
                res = api.post("/api/rules/search", headers=headers, json={"query": query, "limit": 3})
                ms = round((time.perf_counter() - start)*1000, 1)
                top = [h["source"] for h in res.json().get("hits", [])]
                rank = top.index(targets[index])+1 if targets[index] in top else 0
                return [query, targets[index], rank, res.status_code, ms, *top]

            args.output.parent.mkdir(exist_ok=True, parents=True)
            with args.output.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["users","stage_s","query","reference","rank","status","ms",
                                 "top1","top2","top3"])
                for users in args.users:
                    with ThreadPoolExecutor(max_workers=users) as pool:
                        start = time.perf_counter()
                        rows = list(pool.map(search, range(len(CASES))))
                        elapsed = round(time.perf_counter()-start, 3)
                    print(users, elapsed, [r[2] for r in rows], flush=True)
                    writer.writerows([[users, elapsed, *r] for r in rows])
                    stream.flush()
    finally:
        try:
            if admin.has_collection(name, timeout=10):
                admin.drop_collection(name, timeout=30)
                if admin.has_collection(name, timeout=10):
                    raise RuntimeError("Cleanup failed " + name)
            print("Verified cleanup", name)
        finally:
            admin.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--users", type=int, nargs="+", default=[1, 2, 4])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        run(args, directory)
