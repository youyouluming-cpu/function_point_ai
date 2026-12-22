import json
import re
from functools import lru_cache
from pathlib import Path
from threading import Lock

from config.settings import (BGE_PATH, MILVUS_URL, RULE_COLLECTION as COLLECTION,
                             SEARCH_POOL, SEARCH_DENSE_WEIGHT, SEARCH_SPARSE_WEIGHT, SEARCH_TITLE_WEIGHT)


_model_lock = Lock()


def get_model():
    # lru_cache alone may run concurrent cold loads of this multi-GB model.
    with _model_lock:
        return _load_model()


@lru_cache(maxsize=1)
def _load_model():
    if not Path(BGE_PATH).is_dir():
        raise ValueError("找不到本地模型，请检查 BGE_M3_PATH")
    from pymilvus.model.hybrid import BGEM3EmbeddingFunction
    return BGEM3EmbeddingFunction(model_name=BGE_PATH, device="cpu", use_fp16=False)


def index_rules(task, chunks):
    from pymilvus import MilvusClient, DataType
    client = MilvusClient(uri=MILVUS_URL, timeout=8)
    try:
        if not client.has_collection(COLLECTION, timeout=10):
            schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
            for field, size in dict(id=64, task=32, version=256, source=2048,
                                    number=256, kind=64, text=8192).items():
                schema.add_field(field, DataType.VARCHAR, max_length=size, is_primary=field == "id")
            schema.add_field("dense", DataType.FLOAT_VECTOR, dim=1024)
            schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
            indexes = client.prepare_index_params()
            indexes.add_index("dense", index_type="AUTOINDEX", metric_type="COSINE")
            indexes.add_index("sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="IP")
            client.create_collection(COLLECTION, schema=schema, index_params=indexes, timeout=60)
        client.load_collection(COLLECTION, timeout=60)
        uid = task["id"]
        for start in range(0, len(chunks), 8):
            batch = chunks[start:start+8]
            vectors = get_model()([f"{c['source']}\n{c['text']}" if c.get("source") else c["text"]
                                   for c in batch])
            sparse = vectors["sparse"].tocsr()
            rows = []
            for i, chunk in enumerate(batch):
                span = slice(*sparse.indptr[i:i+2])
                rows.append(dict(chunk, id=f"{uid}_{start+i}", task=uid, version=task["version"],
                                 dense=vectors["dense"][i].tolist(),
                                 sparse=dict(zip(sparse.indices[span].tolist(), sparse.data[span].tolist()))))
            client.upsert(COLLECTION, rows, timeout=30)
            if start == 0:
                probe = rows[0]
        options = dict(collection_name=COLLECTION, filter=f'task == "{uid}"',
                       consistency_level="Strong", timeout=30)
        count = client.query(**options, output_fields=["count(*)"])[0]["count(*)"]
        if count != len(chunks):
            raise ValueError("向量数量校验失败")
        for field in ("dense", "sparse"):
            hits = client.search(**options, data=[probe[field]], anns_field=field,
                                 limit=1, output_fields=["text"])
            if not hits[0] or hits[0][0]["entity"]["text"] != probe["text"]:
                raise ValueError(f"{field} 试检索未命中原文")
    finally:
        client.close()

def replace_rules(task, chunks):
    """Remove one task's old vectors, then index its chunks again."""
    from pymilvus import MilvusClient

    client = MilvusClient(uri=MILVUS_URL, timeout=8)
    try:
        if client.has_collection(COLLECTION, timeout=10):
            client.load_collection(COLLECTION, timeout=60)
            client.delete(collection_name=COLLECTION, filter=f'task == "{task["id"]}"', timeout=30)
    finally:
        client.close()
    index_rules(task, chunks)


def _compact(text):
    return re.sub(r"[\s，。？、,.?!：:；;“”\"'（）()#\-]", "", text or "").lower()


def _title(source):
    return re.sub(r"^(?:第\s*\d+\s*页|正文)\s*", "", source or "")


def _lcs_length(a, b):
    best = 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0] * (len(b) + 1)
        for j, y in enumerate(b, 1):
            if x == y:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def rank_hits(query, candidates, limit):
    """Score candidates by normalized dense/sparse scores plus a title match bonus."""
    if not candidates:
        return []
    dense_max = max(item["dense"] for item in candidates.values()) or 1.0
    sparse_max = max(item["sparse"] for item in candidates.values()) or 1.0
    compact_query = _compact(query)
    scored = []
    for item in candidates.values():
        title = _compact(_title(item["entity"].get("source", "")))
        bonus = _lcs_length(compact_query, title) / len(compact_query) if compact_query else 0.0
        score = (SEARCH_DENSE_WEIGHT * item["dense"] / dense_max
                 + SEARCH_SPARSE_WEIGHT * item["sparse"] / sparse_max
                 + SEARCH_TITLE_WEIGHT * bonus)
        scored.append((score, item["entity"]))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [entity for _, entity in scored[:limit]]


def search_rules(uids, query, limit):
    """Hybrid retrieval scoped to the given published imports."""
    from pymilvus import MilvusClient

    uids = list(uids)
    vectors = get_model().encode_queries([query])
    sparse = vectors["sparse"].tocsr()
    inputs = {"dense": vectors["dense"][0].tolist()}
    if sparse.nnz:
        inputs["sparse"] = dict(zip(sparse.indices.tolist(), sparse.data.tolist()))

    scope = set(uids)
    scope_filter = f"task in {json.dumps(uids)}"
    candidates = {}
    client = MilvusClient(uri=MILVUS_URL, timeout=8)
    try:
        client.load_collection(COLLECTION, timeout=60)
        for field, vector in inputs.items():
            hits = client.search(
                collection_name=COLLECTION, data=[vector], anns_field=field,
                filter=scope_filter, limit=max(SEARCH_POOL, limit * 3),
                output_fields=["task", "source", "number", "kind", "text"],
                consistency_level="Strong", timeout=30)[0]
            for hit in hits:
                entity = hit["entity"]
                if entity["task"] not in scope:
                    continue
                item = candidates.setdefault(
                    hit["id"], {"entity": dict(entity, id=hit["id"]), "dense": 0.0, "sparse": 0.0})
                item[field] = hit["distance"]
    finally:
        client.close()
    return rank_hits(query, candidates, limit)
