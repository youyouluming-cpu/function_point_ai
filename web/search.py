import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from processor.import_processor.main_graph import database
from utils.milvus_utils import search_rules
from web.auth import current_role

router = APIRouter(prefix="/api/rules")


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10)


def active_rules(role):
    with database() as db:
        rows = db.execute("""SELECT id,name,version,scope,effective FROM rules
                             WHERE status='active' AND (?='PMO' OR audience IN (?, '全员'))
                             ORDER BY name, id""", (role, role)).fetchall()
    if not rows:
        raise HTTPException(409, "暂无你可检索的生效规范。")
    return [dict(row) for row in rows]


@router.post("/search")
def search(request: SearchRequest, role: str = Depends(current_role)):
    query = request.query.strip()
    if not query:
        raise HTTPException(422, "请输入需求或关键词。")
    rule_list = active_rules(role)
    try:
        hits = search_rules([rule["id"] for rule in rule_list], query, request.limit)
    except Exception as exc:
        logging.getLogger(__name__).exception("Rule retrieval failed")
        raise HTTPException(503, "检索失败，请检查 BGE-M3 模型和 Milvus 服务。") from exc
    if {rule["id"] for rule in active_rules(role)} != {rule["id"] for rule in rule_list}:
        raise HTTPException(409, "生效规范已切换，请重新检索。")
    allowed = {rule["id"] for rule in rule_list}
    return {"rules": rule_list, "hits": [hit for hit in hits if hit.get("task") in allowed]}
