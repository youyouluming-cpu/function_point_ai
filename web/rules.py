import asyncio
import hashlib
import json
from datetime import date
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Header, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from processor.import_processor.main_graph import database, run_import


def pmo(x_role: str = Header("")):
    if x_role != "PMO":
        raise HTTPException(403, "仅限 PMO")


router = APIRouter(prefix="/api/rules", dependencies=[Depends(pmo)])


@router.post("", status_code=202)
def upload(background: BackgroundTasks, file: UploadFile, name: str = Form(),
           version: str = Form(), scope: str = Form(), effective: date = Form()):
    name, version, scope = name.strip(), version.strip(), scope.strip()
    if not all((name, version, scope)) or len(version) > 60 or max(len(name), len(scope)) > 300:
        raise HTTPException(422, "请检查名称、版本和适用范围")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".md", ".txt", ".docx", ".pdf"}:
        raise HTTPException(415, "仅支持 MD、TXT、DOCX 和文本 PDF")
    data = file.file.read(5 * 1024**2 + 1)
    if not data or len(data) > 5 * 1024**2:
        raise HTTPException(422, "文件不能为空或超过 5 MB")
    digest = hashlib.sha256(data).hexdigest()
    uid = uuid4().hex
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT id FROM rules WHERE digest=? AND status!='failed'", (digest,)).fetchone()
        if previous:
            return {"id": previous[0], "duplicate": True}
        if db.execute("SELECT 1 FROM rules WHERE name=? AND version=? AND status!='failed'",
                      (name, version)).fetchone():
            raise HTTPException(409, "版本已存在，请使用新版本号")
        db.execute("""INSERT INTO rules(id,name,version,scope,effective,filename,digest,status)
                      VALUES(?,?,?,?,?,?,?,'queued')""",
                   (uid, name, version, scope, effective.isoformat(), file.filename, digest))
    background.add_task(run_import, uid, version, ext, data)
    return {"id": uid, "duplicate": False}


@router.get("")
def history():
    with database() as db:
        return [dict(r) for r in db.execute("""SELECT id,name,version,scope,effective,filename,status,error,
            json_array_length(chunks) AS total FROM rules ORDER BY rowid DESC""")]


@router.get("/{uid}")
def preview(uid: str):
    with database() as db:
        row = db.execute("SELECT * FROM rules WHERE id=?", (uid,)).fetchone()
        if not row:
            raise HTTPException(404, "任务不存在")
        return dict(dict(row), chunks=json.loads(row["chunks"]))


@router.get("/{uid}/events")
def events(uid: str):
    preview(uid)

    async def stream():
        while True:
            with database() as db:
                status = db.execute("SELECT status FROM rules WHERE id=?", (uid,)).fetchone()[0]
            yield f"data: {status}\n\n"
            if status not in ("queued", "parsing", "indexing"):
                return
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/{uid}/publish")
def publish(uid: str):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        target = db.execute("SELECT name FROM rules WHERE id=? AND status='ready' AND effective<=?",
                            (uid, date.today().isoformat())).fetchone()
        if not target:
            raise HTTPException(409, "仅可发布已到生效日的待发布版本")
        db.execute("UPDATE rules SET status='inactive' WHERE status='active' AND name=?", (target["name"],))
        db.execute("UPDATE rules SET status='active' WHERE id=?", (uid,))
    return {"status": "active"}
