"""Start missing services and keep ownership of only those children."""
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
HOME = "http://127.0.0.1:5173/"
API = "http://127.0.0.1:8010/api/health"


def ready(client, url):
    try:
        response = client.get(url)
        if response.status_code != 200:
            return False
        if url == HOME:
            return "Vue.createApp" in response.text
        return response.json().get("sqlite") == "ready"
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def main():
    children = []
    try:
        with httpx.Client(timeout=1, trust_env=False) as client:
            for url, script in [(API, "main.py"), (HOME, "frontend/server.py")]:
                if not ready(client, url):
                    children.append(subprocess.Popen([sys.executable, "-B", script], cwd=ROOT))
            for _ in range(120):
                if any(child.poll() is not None for child in children):
                    raise SystemExit("Service exited. Check ports 8010 and 5173.")
                if ready(client, HOME) and ready(client, HOME + "api/health"):
                    break
                time.sleep(0.25)
            else:
                raise SystemExit("Startup timed out.")
        try:
            os.startfile(HOME)
        except (OSError, AttributeError):
            print("Open manually:", HOME)
        while children:
            if any(child.poll() is not None for child in children):
                raise SystemExit("Service stopped.")
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
            child.wait()


if __name__ == "__main__":
    main()
