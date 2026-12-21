from contextlib import asynccontextmanager
import sqlite3
from contextlib import closing
from fastapi import FastAPI
from fastapi.responses import FileResponse
from config.settings import ROOT, DATA_DIR, DATABASE
from processor.import_processor.main_graph import initialize
from web.rules import router


@asynccontextmanager
async def lifespan(app):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, boundary TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
    initialize()
    yield


app = FastAPI(title="智能功能点度量平台", version="0.1.0", lifespan=lifespan)
app.include_router(router)


@app.get("/rules", include_in_schema=False)
def rules_page():
    return FileResponse(ROOT / "web" / "rules.html")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(ROOT / "web" / "index.html", media_type="text/html")


@app.get("/api/health")
def health():
    with closing(sqlite3.connect(DATABASE)) as db:
        db.execute("SELECT id FROM projects LIMIT 1")
    return {"status": "ok", "sqlite": "ready", "milvus": "on_demand", "llm": "not_connected"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8010)

