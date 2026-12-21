"""Windows double-click entry point."""
import json
import os
import threading
import time
from http.client import HTTPConnection

URL = "http://127.0.0.1:8010/"


def ready():
    connection = HTTPConnection("127.0.0.1", 8010, timeout=1)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        return response.status == 200 and json.load(response).get("sqlite") == "ready"
    except (OSError, ValueError, AttributeError):
        return False
    finally:
        connection.close()


def open_home():
    for _ in range(120):
        if ready():
            try:
                os.startfile(URL)
            except OSError:
                print("Open manually:", URL)
            return
        time.sleep(0.25)
    print("Still waiting. Open manually when ready:", URL)


if __name__ == "__main__":
    if ready():
        open_home()
    else:
        import uvicorn
        from main import app

        threading.Thread(target=open_home, daemon=True).start()
        uvicorn.run(app, host="127.0.0.1", port=8010)
