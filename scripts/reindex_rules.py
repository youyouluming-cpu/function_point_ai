"""重新清洗并向量化已导入规范，无需重新上传文件。用法：python scripts/reindex_rules.py [--uid ID] [--source-dir DIR]"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from processor.import_processor.main_graph import database, ensure_chunk_count, worker
from processor.import_processor.parser import is_heading, parse
from utils.milvus_utils import replace_rules


def clean(chunks):
    return [c for c in chunks if not ("\n" not in c["text"].strip() and is_heading(c["text"].strip()))]


def main():
    parser = argparse.ArgumentParser(description="重建已导入规范的切片与向量索引")
    parser.add_argument("--uid", action="append", help="只处理指定任务 ID，可重复传入")
    parser.add_argument("--source-dir", help="从该目录按记录的文件名重新解析后再重建，用于应用新的切片参数")
    args = parser.parse_args()
    with database() as db:
        ensure_chunk_count(db)
        rows = [dict(r) for r in db.execute(
            "SELECT id,name,version,status,filename,chunks FROM rules "
            "WHERE status IN ('ready','active','inactive') ORDER BY rowid")]
    selected = [r for r in rows if not args.uid or r["id"] in args.uid]
    if not selected:
        print("没有可重建的规范")
        return
    failed = 0
    for row in selected:
        if args.source_dir:
            source = Path(args.source_dir) / Path(row["filename"] or "").name
            if not source.is_file():
                failed += 1
                print("失败（找不到源文件）:", row["name"], row["version"], row["filename"])
                continue
            try:
                chunks = parse(source.suffix.lower(), source.read_bytes())
            except Exception as exc:
                failed += 1
                print("解析失败:", row["name"], row["version"], type(exc).__name__, str(exc)[:160])
                continue
        else:
            chunks = clean(json.loads(row["chunks"]))
        if not chunks:
            print("跳过（无正文片段）:", row["name"], row["version"])
            continue
        with worker:
            try:
                replace_rules(row, chunks)
                with database() as db:
                    db.execute("UPDATE rules SET chunks=?, chunk_count=?, error='' WHERE id=?",
                               (json.dumps(chunks, ensure_ascii=False), len(chunks), row["id"]))
                print("已重建:", row["name"], row["version"], len(chunks), "个片段")
            except Exception as exc:
                failed += 1
                print("失败:", row["name"], row["version"], type(exc).__name__, str(exc)[:160])
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
