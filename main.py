from contextlib import asynccontextmanager
import sqlite3
from contextlib import closing
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from config import settings
from config.settings import DATA_DIR, DATABASE
from processor.analysis_processor.analyzer import initialize_analysis
from processor.import_processor.main_graph import initialize
from web.auth import load_keys
from web.analysis import router as analysis_router
from web.rules import router
from web.search import router as search_router


@asynccontextmanager
async def lifespan(app):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, boundary TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
    app.state.role_keys = load_keys(DATA_DIR)
    initialize()
    initialize_analysis()
    yield


app = FastAPI(title="智能功能点度量平台", version="0.1.0", lifespan=lifespan)
app.include_router(search_router)
app.include_router(analysis_router)
app.include_router(router)


@app.get("/rules", include_in_schema=False)
def rules_page():
    return RedirectResponse("http://127.0.0.1:5173/rules")


@app.get("/analysis", include_in_schema=False)
def analysis_page():
    return RedirectResponse("http://127.0.0.1:5173/analysis")


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("http://127.0.0.1:5173/")


@app.get("/api/health")
def health():
    with closing(sqlite3.connect(DATABASE)) as db:
        db.execute("SELECT id FROM projects LIMIT 1")
    llm = "configured" if settings.OPENAI_API_KEY and settings.LLM_DEFAULT_MODEL else "not_connected"
    return {"status": "ok", "sqlite": "ready", "milvus": "on_demand", "llm": llm}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8010)
