import json
import re

from config import settings
from processor.import_processor.main_graph import database
from processor.import_processor.parser import pages
from utils.llm_utils import LLMError, chat_json
from utils.milvus_utils import search_rules

TYPES = ("ILF", "EIF", "EI", "EO", "EQ")
LEVELS = ("低", "中", "高")
SUPPORTED = {".md", ".txt", ".docx", ".pdf"}
FIELDS = {"error", "model", "rules", "evidence", "points", "summary", "questions"}

SYSTEM_PROMPT = """你是资深软件功能点分析专家，熟悉 IFPUG 详细计数法。
你会收到一份需求文档和若干从当前生效规范中检索出的条文。请严格依据这些条文识别需求中的功能点，只输出一个 JSON 对象，不要输出 Markdown 或额外说明。
要求：
1. 每个功能点的 type 必须是 ILF、EIF、EI、EO、EQ 之一。
2. evidence 只能填写所提供条文的编号（如 "C1"），不得编造条文；没有直接依据时 evidence 留空并在 questions 中说明。
3. 依据规范估算 ret、ftr、det（非负整数）、complexity（低/中/高）和 ufp；数据功能重点说明 RET/DET，事务功能重点说明 FTR/DET。
4. 不要遗漏独立的业务过程，也不要把内部技术步骤重复计为多个功能点。
5. 信息不足时在 questions 中列出待确认问题，并降低 confidence（0~1）。
输出 JSON 结构：
{"summary":"总体分析说明","function_points":[{"name":"功能点名称","type":"EI","description":"功能说明","data_groups":["涉及的数据组"],"ret":0,"ftr":1,"det":6,"complexity":"低","ufp":3,"evidence":["C1"],"confidence":0.8,"questions":["待确认问题"]}],"questions":["整体待确认问题"]}"""


def initialize_analysis():
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS analyses (
            id TEXT PRIMARY KEY, project TEXT, title TEXT, filename TEXT DEFAULT '',
            requirement TEXT, status TEXT, error TEXT DEFAULT '', model TEXT DEFAULT '',
            rules TEXT DEFAULT '[]', evidence TEXT DEFAULT '[]', points TEXT DEFAULT '[]',
            summary TEXT DEFAULT '', questions TEXT DEFAULT '[]',
            created TEXT DEFAULT CURRENT_TIMESTAMP, updated TEXT DEFAULT CURRENT_TIMESTAMP)""")
        if "totals" not in {row["name"] for row in db.execute("PRAGMA table_info(analyses)")}:
            db.execute("ALTER TABLE analyses ADD COLUMN totals TEXT")
        # Backfill legacy rows without reading full requirements or evidence.
        for row in db.execute("SELECT id,points FROM analyses WHERE totals IS NULL"):
            totals = summarize(_decode_list(row["points"]))
            db.execute("UPDATE analyses SET totals=? WHERE id=?", (_jsonify(totals), row["id"]))
        db.execute("""UPDATE analyses SET status='failed', error='服务中断，请重新提交分析'
                      WHERE status IN ('queued','retrieving','identifying')""")


def _jsonify(value):
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value


def update(uid, status, **fields):
    unknown = set(fields) - FIELDS
    if unknown:
        raise KeyError(f"未知字段: {sorted(unknown)}")
    assignments = ["status=?", "updated=CURRENT_TIMESTAMP"]
    values = [status]
    if "points" in fields:
        fields["totals"] = summarize(fields["points"])
    for key, value in fields.items():
        assignments.append(f"{key}=?")
        values.append(_jsonify(value))
    values.append(uid)
    with database() as db:
        db.execute(f"UPDATE analyses SET {', '.join(assignments)} WHERE id=?", values)


def _decode_list(value):
    try:
        return json.loads(value or "null") or []
    except ValueError:
        return []


def _decode(row):
    data = dict(row)
    for key in ("rules", "evidence", "points", "questions"):
        data[key] = _decode_list(data.get(key))
    data["summary"] = data.get("summary") or ""
    data["totals"] = summarize(data["points"])
    return data


def summarize(points):
    by_type = {kind: {"count": 0, "ufp": 0.0} for kind in TYPES}
    for point in points:
        bucket = by_type.setdefault(point.get("type", ""), {"count": 0, "ufp": 0.0})
        bucket["count"] += 1
        bucket["ufp"] = round(bucket["ufp"] + float(point.get("ufp", 0) or 0), 2)
    return {"count": len(points),
            "ufp": round(sum(float(p.get("ufp", 0) or 0) for p in points), 2),
            "by_type": by_type}


def get_analysis(uid):
    with database() as db:
        row = db.execute("SELECT * FROM analyses WHERE id=?", (uid,)).fetchone()
    return _decode(row) if row else None


def list_analyses():
    with database() as db:
        rows = db.execute("""SELECT id,project,title,filename,status,error,model,created,updated,totals
                             FROM analyses ORDER BY rowid DESC""").fetchall()
    return [dict(row, totals=json.loads(row["totals"]) if row["totals"] else summarize([]))
            for row in rows]


def _active_rules():
    with database() as db:
        rows = [dict(row) for row in db.execute(
            """SELECT id,name,version,scope,effective FROM rules
               WHERE status='active' ORDER BY name, id""")]
    if not rows:
        raise ValueError("暂无生效规范，请先在规范知识库发布版本")
    return rows


def extract_text(ext, data):
    if ext not in SUPPORTED:
        raise ValueError("仅支持 MD、TXT、DOCX 和 PDF 文件")
    parts = [body.strip() for _, body in pages(ext, data) if body.strip()]
    text = "\n".join(parts).strip()
    if not text:
        raise ValueError("文件中没有可识别的文字内容")
    return text


def retrieval_queries(text, limit=4):
    """Split a requirement into a few representative sentences used as retrieval queries."""
    sentences = []
    for line in (text or "").splitlines():
        line = line.lstrip("# ").strip()
        if not line:
            continue
        for piece in re.split(r"(?<=[。；！？])", line):
            piece = re.sub(r"\s+", " ", piece).strip()
            if len(piece) >= 4:
                sentences.append(piece[:200])
    if not sentences and (text or "").strip():
        sentences = [re.sub(r"\s+", " ", text).strip()[:300]]
    if len(sentences) > limit:
        step = len(sentences) / limit
        sentences = [sentences[int(i * step)] for i in range(limit)]
    return sentences[:limit]


def retrieve_evidence(text, rules, top_k=None, per_query=3):
    """Retrieve clauses from the active rules and label them C1..Cn for prompt citation."""
    top_k = top_k or settings.ANALYSIS_TOP_K
    uids = [rule["id"] for rule in rules]
    rule_map = {rule["id"]: rule for rule in rules}
    hits, seen = [], set()
    for query in retrieval_queries(text):
        for hit in search_rules(uids, query, per_query):
            if hit.get("id") in seen:
                continue
            seen.add(hit.get("id"))
            hits.append(hit)
            if len(hits) >= top_k:
                break
        if len(hits) >= top_k:
            break
    evidence = []
    for i, hit in enumerate(hits, 1):
        rule = rule_map.get(hit.get("task"), {})
        evidence.append({
            "key": f"C{i}", "id": hit.get("id", ""), "rule_id": hit.get("task", ""),
            "rule_name": rule.get("name", ""), "version": rule.get("version", ""),
            "number": hit.get("number", ""), "kind": hit.get("kind", ""),
            "source": hit.get("source", ""), "text": hit.get("text", ""),
        })
    return evidence


def build_messages(requirement, evidence):
    clauses = []
    for item in evidence:
        clauses.append(
            f"[{item['key']}] 规范：{item['rule_name']} {item['version']} | 编号：{item.get('number') or '无'} "
            f"| 类型：{item.get('kind') or '无'} | 出处：{item.get('source')}\n{item['text']}")
    clause_block = "\n\n".join(clauses) or "（未检索到相关条文）"
    user = (f"【生效规范条文】\n{clause_block}\n\n"
            f"【需求文档】\n{requirement[:settings.ANALYSIS_PROMPT_CHARS]}")
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def _int(value, default=0):
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return number if number >= 0 else default


def _float(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return round(number, 2) if number >= 0 else default


def _text_list(value, limit=5, size=200):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip()[:size] for item in value if str(item).strip()][:limit]


def _keys(value, valid):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    keys = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("key") or item.get("id") or ""
        key = str(item).strip().strip("[]").upper()
        if key in valid and key not in keys:
            keys.append(key)
    return keys


def normalize_points(raw_points, valid_keys):
    if not isinstance(raw_points, list):
        return []
    points = []
    for raw in raw_points[:100]:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:120]
        kind = str(raw.get("type") or "").strip().upper()
        if not name or kind not in TYPES:
            continue
        level = str(raw.get("complexity") or "中").strip()
        if level not in LEVELS:
            level = "中"
        groups = raw.get("data_groups") or []
        groups = _text_list(groups, limit=10, size=80) if isinstance(groups, list) else []
        confidence = _float(raw.get("confidence", 0.8), 0.8)
        points.append({
            "name": name, "type": kind,
            "description": str(raw.get("description") or "").strip()[:1000],
            "data_groups": groups,
            "ret": _int(raw.get("ret", 0)), "ftr": _int(raw.get("ftr", 0)), "det": _int(raw.get("det", 0)),
            "complexity": level, "ufp": _float(raw.get("ufp", 0)),
            "evidence": _keys(raw.get("evidence"), valid_keys),
            "confidence": min(max(confidence, 0.0), 1.0),
            "questions": _text_list(raw.get("questions")),
            "reviewed": bool(raw.get("reviewed", False)),
        })
    return points


def identify_function_points(requirement, evidence):
    data = chat_json(build_messages(requirement, evidence))
    valid = {item["key"] for item in evidence}
    return {
        "summary": str(data.get("summary") or "").strip()[:2000],
        "points": normalize_points(data.get("function_points"), valid),
        "questions": _text_list(data.get("questions")),
    }


def run_analysis(uid, requirement):
    stage = "queued"
    try:
        stage = "retrieving"
        update(uid, "retrieving", error="")
        rules = _active_rules()
        evidence = retrieve_evidence(requirement, rules)
        stage = "identifying"
        update(uid, "identifying", rules=rules, evidence=evidence)
        result = identify_function_points(requirement, evidence)
        update(uid, "ready", points=result["points"], summary=result["summary"],
               questions=result["questions"], error="")
    except Exception as exc:
        if isinstance(exc, (ValueError, LLMError)):
            message = str(exc)[:240]
        else:
            message = f"{type(exc).__name__} · {str(exc)[:200]}"
        update(uid, "failed", error=f"{stage} · {message}")


def save_points(uid, points):
    row = get_analysis(uid)
    if row is None:
        raise LookupError("分析任务不存在")
    if row["status"] != "ready":
        raise ValueError("仅可修改已完成分析的功能点")
    valid = {item["key"] for item in row["evidence"]}
    cleaned = normalize_points(points, valid)
    update(uid, "ready", points=cleaned, error="")
    return get_analysis(uid)
