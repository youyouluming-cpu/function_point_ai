"""Locust worker invoked by benchmark.py in a separate interpreter."""
from locust import HttpUser, task, constant
from locust.env import Environment
import csv
import gevent
import itertools
import json
import os
import sys
import time
from pathlib import Path


def run(host, output, seconds, *stages):
    key = json.loads(Path(os.environ["FP_DATA_DIR"], "role-keys.json").read_text(encoding="utf8"))["PMO"]
    paths = ["analysis", "rules", "analysis/1", "analysis", "rules", "health", "analysis/1/events"]

    class Reviewer(HttpUser):
        wait_time = constant(0)

        def on_start(self):
            self.client.headers["Authorization"] = "Bearer " + key
            self.steps = itertools.cycle(paths)

        @task
        def review(self):
            path = next(self.steps)
            with self.client.get("/api/" + path, catch_response=True, timeout=10) as res:
                if res.status_code != 200:
                    res.failure(f"HTTP {res.status_code}")
                    return
                try:
                    if path == "analysis":
                        rows = res.json()
                        ok = len(rows) == 160 and rows[0]["totals"]["ufp"] == 96
                    elif path == "rules":
                        rows = res.json()
                        ok = len(rows) == 60 and rows[0]["total"] == 80
                    elif path == "health":
                        ok = res.json()["sqlite"] == "ready"
                    elif path.endswith("events"):
                        ok = "data: ready" in res.text
                    else:
                        ok = res.json()["totals"]["count"] == 24
                except (ValueError, KeyError, TypeError, IndexError):
                    ok = False
                if not ok:
                    res.failure("unexpected response")

    for users in map(int, stages):
        env = Environment(user_classes=[Reviewer], host=host, stop_timeout=12)
        runner = env.create_local_runner()
        runner.start(users, spawn_rate=users)
        gevent.sleep(3)
        env.stats.reset_all()
        start = time.perf_counter()
        gevent.sleep(int(seconds))
        runner.quit()
        elapsed = time.perf_counter() - start
        with open(output, "a", newline="") as out:
            for row in [*env.stats.entries.values(), env.stats.total]:
                result = [users, row.name, row.num_requests, row.num_failures,
                          round(row.num_requests / elapsed, 2),
                          *(row.get_response_time_percentile(p) for p in (.5, .95, .99)),
                          round(elapsed, 3)]
                csv.writer(out).writerow(result)
                if row is env.stats.total:
                    print(result, flush=True)
        if env.stats.errors:
            print([str(e.error) for e in env.stats.errors.values()])


if __name__ == "__main__":
    run(*sys.argv[1:])
