import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from processor.import_processor.main_graph import database
from utils.milvus_utils import search_rules
from web.rules import pmo

router = APIRouter(prefix="/api/rules", dependencies=[Depends(pmo)])


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10)


def active_rules():
    with database() as db:
        rows = db.execute("""SELECT id,name,version,scope,effective FROM rules
                             WHERE status='active' ORDER BY name, id""").fetchall()
    if not rows:
        raise HTTPException(409, "暂无生效规范，请先在规范知识库发布版本。")
    return [dict(row) for row in rows]


@router.post("/search")
def search(request: SearchRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(422, "请输入需求或关键词。")
    rule_list = active_rules()
    try:
        hits = search_rules([rule["id"] for rule in rule_list], query, request.limit)
    except Exception as exc:
        logging.getLogger(__name__).exception("Rule retrieval failed")
        raise HTTPException(503, "检索失败，请检查 BGE-M3 模型和 Milvus 服务。") from exc
    if {rule["id"] for rule in active_rules()} != {rule["id"] for rule in rule_list}:
        raise HTTPException(409, "生效规范已切换，请重新检索。")
    return {"rules": rule_list, "hits": hits}
