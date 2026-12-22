"""Local-only HTTP benchmark. Run with --help for options. Requires locust."""
import argparse
import csv
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def seed():
    from processor.import_processor.main_graph import initialize, database
    from processor.analysis_processor.analyzer import initialize_analysis, normalize_points
    initialize()
    initialize_analysis()
    chunk = dict(source="正文 第一章", text="用户可以查询客户档案。" * 32, kind="EQ", number="1")
    points = normalize_points([dict(name=f"查询{i}", type="EQ", ufp=4, evidence=["C1"],
                                    description="客户资料查询" * 8) for i in range(24)], {"C1"})
    dumps = lambda v: json.dumps(v, ensure_ascii=False)
    with database() as db:
        db.executemany("""INSERT INTO rules(id,name,version,status,chunks)
                          VALUES(?,?,'v1','ready',?)""",
                       [(str(i), f"规范{i}", dumps([chunk]*80)) for i in range(60)])
        db.executemany("""INSERT INTO analyses(id,project,title,status,requirement,evidence,points)
                          VALUES(?,'演示',?,'ready',?,?,?)""",
                       [(str(i), f"分析{i}", "查询客户。" * 800,
                         dumps([dict(chunk, key=f"C{j+1}") for j in range(8)]), dumps(points))
                        for i in range(160)])


def serve(kind, upstream):
    import uvicorn
    folder = Path(os.environ["FP_DATA_DIR"])
    if kind == "api" and any(folder.iterdir()):
        raise RuntimeError("Seeding requires an empty temporary directory")
    sys.path.insert(0, str(Path.cwd()))
    if kind == "api":
        from main import app
        seed()
    else:
        from frontend import server
        server.API = upstream
        app = server.app
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        Path(os.environ["FP_DATA_DIR"], kind).write_text(str(sock.getsockname()[1]))
        uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[sock])


def start(stack, root, folder, kind, upstream=""):
    import httpx
    env = dict(os.environ, FP_DATA_DIR=str(folder), OPENAI_API_KEY="", OPENAI_API_BASE="")
    child = subprocess.Popen([sys.executable, "-B", __file__, "serve", kind, upstream],
                             env=env, cwd=root)
    stack.callback(child.wait)
    stack.callback(child.terminate)
    with httpx.Client(trust_env=False, timeout=1) as client:
        for _ in range(300):
            if child.poll() is not None:
                raise RuntimeError(f"{kind} exited")
            if (folder / kind).exists():
                port = (folder / kind).read_text()
                url = f"http://127.0.0.1:{port}"
                try:
                    if port and client.get(url + "/api/health").status_code == 200:
                        return url
                except httpx.HTTPError:
                    pass
            time.sleep(.1)
    raise TimeoutError(kind)


def main():
    import httpx
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--users", nargs="+", type=int, default=[1, 8, 24])
    parser.add_argument("--seconds", type=int, default=15)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        folder = Path(directory)
        api = start(stack, args.root, folder, "api")
        proxy = start(stack, args.root, folder, "proxy", api)
        key = json.loads((folder / "role-keys.json").read_text(encoding="utf8"))["PMO"]
        with httpx.Client(trust_env=False, headers={"Authorization": "Bearer " + key}) as client:
            path = "/api/analysis/0/points"
            points = client.get(api + "/api/analysis/0").raise_for_status().json()["points"]
            for host in [api, proxy]:
                response = client.put(host + path, json={"points": points})
                print("PUT", host, response.status_code, flush=True)
                if response.is_success:
                    assert response.json()["totals"]["ufp"] == 96
        args.output.parent.mkdir(exist_ok=True, parents=True)
        with args.output.open("w", newline="") as out:
            csv.writer(out).writerow(["users","endpoint","requests","failures","rps",
                                      "p50_ms","p95_ms","p99_ms","seconds"])
        subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("load_mix.py")),
                        proxy, str(args.output), str(args.seconds), *map(str, args.users)],
                       env=dict(os.environ, FP_DATA_DIR=directory, NO_PROXY="127.0.0.1"), check=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve(*sys.argv[2:])
    else:
        main()
