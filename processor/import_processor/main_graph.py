import json
import sqlite3
from contextlib import closing, contextmanager
from threading import Lock

from langgraph.graph import StateGraph, START, END
from config import settings
from utils.milvus_utils import index_rules
from .parser import parse

worker = Lock()


@contextmanager
def database():
    with closing(sqlite3.connect(settings.DATABASE)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def ensure_chunk_count(db):
    if "chunk_count" not in {row["name"] for row in db.execute("PRAGMA table_info(rules)")}:
        db.execute("ALTER TABLE rules ADD COLUMN chunk_count INTEGER")
    db.execute("""UPDATE rules SET chunk_count=json_array_length(chunks)
                  WHERE chunk_count IS NULL""")


def initialize():
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS rules (
            id TEXT PRIMARY KEY, name TEXT, version TEXT, scope TEXT, effective TEXT,
            filename TEXT, digest TEXT, status TEXT, error TEXT DEFAULT '',
            chunks TEXT DEFAULT '[]', created TEXT DEFAULT CURRENT_TIMESTAMP)""")
        if "audience" not in {row["name"] for row in db.execute("PRAGMA table_info(rules)")}:
            db.execute("ALTER TABLE rules ADD COLUMN audience TEXT NOT NULL DEFAULT 'PMO'")
        ensure_chunk_count(db)
        db.execute("""UPDATE rules SET status='failed', error='服务中断，请重新上传'
                      WHERE status IN ('queued','parsing','indexing')""")


def update(uid, status, error="", chunks=None):
    with database() as db:
        if chunks is None:
            db.execute("UPDATE rules SET status=?,error=? WHERE id=?", (status, error, uid))
        else:
            db.execute("UPDATE rules SET status=?,error=?,chunks=?,chunk_count=? WHERE id=?",
                       (status, error, json.dumps(chunks, ensure_ascii=False), len(chunks), uid))


def split(state):
    update(state["id"], "parsing")
    state["chunks"] = parse(state["ext"], state.pop("data"))
    return state


def embed(state):
    update(state["id"], "indexing", chunks=state["chunks"])
    index_rules(state, state["chunks"])
    return state


builder = StateGraph(dict)
builder.add_node("split", split)
builder.add_node("embed", embed)
builder.add_edge(START, "split")
builder.add_edge("split", "embed")
builder.add_edge("embed", END)
graph = builder.compile()


def run_import(uid, version, ext, data):
    with worker:
        try:
            graph.invoke(dict(id=uid, version=version, ext=ext, data=data))
            update(uid, "ready")
        except Exception as exc:
            with database() as db:
                stage = db.execute("SELECT status FROM rules WHERE id=?", (uid,)).fetchone()[0]
            tip = "请检查文件格式和 UTF-8 编码" if stage == "parsing" else "请检查 BGE 模型和 Milvus 连接"
            reason = str(exc)[:160] if type(exc) is ValueError else tip
            update(uid, "failed", f"{stage} · {type(exc).__name__} · {reason}")
