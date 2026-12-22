import asyncio
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from config import settings
from processor.analysis_processor.analyzer import (SUPPORTED, extract_text, get_analysis,
                                                  list_analyses, run_analysis, save_points)
from processor.import_processor.main_graph import database
from web.rules import pmo

router = APIRouter(prefix="/api/analysis", dependencies=[Depends(pmo)])
PENDING = ("queued", "retrieving", "identifying")


class PointsUpdate(BaseModel):
    points: list[dict] = Field(max_length=100)


@router.post("", status_code=202)
def create_analysis(background: BackgroundTasks, project: str = Form(), title: str = Form(),
                    requirement: str = Form(""), file: UploadFile | None = File(None)):
    project, title, requirement = project.strip(), title.strip(), requirement.strip()
    if not project or not title or len(project) > 200 or len(title) > 200:
        raise HTTPException(422, "请填写项目名称和需求名称，各不超过 200 字")
    file_text, filename = "", ""
    if file is not None and file.filename:
        ext = Path(file.filename).suffix.lower()
        if ext not in SUPPORTED:
            raise HTTPException(415, "仅支持 MD、TXT、DOCX 和 PDF 文件")
        data = file.file.read(settings.ANALYSIS_MAX_FILE + 1)
        if not data or len(data) > settings.ANALYSIS_MAX_FILE:
            raise HTTPException(422, "文件不能为空或超过大小限制")
        try:
            file_text = extract_text(ext, data)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        filename = file.filename
    text = "\n\n".join(part for part in (requirement, file_text) if part).strip()
    if not text:
        raise HTTPException(422, "请输入需求内容或上传需求文档")
    if len(text) > settings.ANALYSIS_MAX_CHARS:
        raise HTTPException(422, f"需求内容不能超过 {settings.ANALYSIS_MAX_CHARS} 字")
    uid = uuid4().hex
    with database() as db:
        db.execute("""INSERT INTO analyses(id,project,title,filename,requirement,status,model)
                      VALUES(?,?,?,?,?,?,?)""",
                   (uid, project, title, filename, text, "queued", settings.LLM_DEFAULT_MODEL))
    background.add_task(run_analysis, uid, text)
    return {"id": uid}


@router.get("")
def history():
    return JSONResponse(list_analyses())


@router.get("/{uid}")
def detail(uid: str):
    item = get_analysis(uid)
    if not item:
        raise HTTPException(404, "分析任务不存在")
    return item


@router.get("/{uid}/events")
def events(uid: str):
    def read_status():
        with database() as db:
            row = db.execute("SELECT status FROM analyses WHERE id=?", (uid,)).fetchone()
        if not row:
            raise HTTPException(404, "分析任务不存在")
        return row[0]

    async def stream(status):
        while True:
            yield f"data: {status}\n\n"
            if status not in PENDING:
                return
            await asyncio.sleep(1)
            status = await asyncio.to_thread(read_status)
    return StreamingResponse(stream(read_status()), media_type="text/event-stream")


@router.put("/{uid}/points")
def update_points(uid: str, payload: PointsUpdate):
    try:
        return save_points(uid, payload.points)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
