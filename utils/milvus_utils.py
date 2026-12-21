from functools import lru_cache
from pathlib import Path

from config.settings import BGE_PATH, MILVUS_URL, RULE_COLLECTION as COLLECTION


@lru_cache(maxsize=1)
def get_model():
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
            vectors = get_model()([c["text"] for c in batch])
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
