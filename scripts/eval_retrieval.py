"""Offline BGE-M3 exact search over the course Markdown files, without Milvus or an LLM."""
import csv
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ.setdefault("OMP_NUM_THREADS", "4")
from processor.import_processor.parser import parse
from processor.analysis_processor.analyzer import extract_text
from utils.milvus_utils import get_model, rank_hits, SEARCH_POOL

# One reference heading per question. Check that each heading still exists exactly once.
CASES = [
    ("用不同编程语言实现相同需求会改变功能规模吗", "功能点衡量什么"),
    ("前后端分别部署时应用边界如何定", "先确定统计范围"),
    ("五类功能的英文全称是什么", "五类功能如何识别"),
    ("同一查询同时支持手机和网页会重复计数吗", "如何划分一个基本过程"),
    ("客户表和联系方式表一定算两个逻辑文件吗", "一张数据库表"),
    ("调用邮件发送接口能认定为EIF吗", "每调用一个外部"),
    ("余额明细和现场汇总的报表有什么区别", "报表一定是"),
    ("文档上传后切片和向量入库各算几个功能点", "知识库项目"),
    ("如何按类型和复杂度分组计算UFP总分", "计算步骤与公式"),
    ("列表同一列展示一千行算多少DET", "DET 数据元素类型"),
    ("没有子组时RET取几", "RET 记录元素类型"),
    ("先读取再写入同一个逻辑文件FTR怎么计数", "FTR 引用文件类型"),
    ("ILF和EIF的RET与DET复杂度矩阵", "ILF 内部逻辑文件"),
    ("EI的FTR和DET复杂度矩阵", "EI 外部输入"),
    ("EO与EQ共用的复杂度矩阵有哪些区间", "EO 外部输出"),
    ("五类功能的低中高UFP权重表", "每项功能的 UFP"),
    ("银行客户管理完整案例中六项功能的字段数分别是多少", "银行客户管理模块"),
    ("新增客户的12个DET具体由哪些部分组成", "逐项复核"),
    ("31个功能点怎么换算成人日", "如何换算工作量"),
    ("需求变更时净变化和改造规模如何记录", "变更与复核"),
]


def main(folder, output):
    import numpy as np
    from scipy.sparse import vstack
    chunks = [c for path in sorted(folder.glob("*.md")) for c in parse(".md", path.read_bytes())]
    expected = []
    for _, label in CASES:
        target, = [c["source"] for c in chunks if label in c["source"].split(" / ")[-1]]
        expected.append(target)
    for path in sorted((ROOT / "docs/需求测试文档").glob("*.docx")):
        print(path.name, len(extract_text(".docx", path.read_bytes())))
    start = time.perf_counter()
    model = get_model()
    texts = [c["source"] + "\n" + c["text"] for c in chunks]
    vectors = [model(texts[i:i+2]) for i in range(0, len(texts), 2)]
    print(len(chunks), "chunks, load + encode (s)", round(time.perf_counter()-start, 2))
    dense = np.vstack([v["dense"] for v in vectors])
    sparse = vstack([v["sparse"] for v in vectors])
    output.parent.mkdir(exist_ok=True, parents=True)
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["query","reference","rank","top1","top2","top3","encode_ms"])
        for (query, _), target in zip(CASES, expected):
            start = time.perf_counter()
            q = model.encode_queries([query])
            ms = round((time.perf_counter()-start)*1000, 1)
            scores = {"dense": dense @ q["dense"][0],
                      "sparse": (sparse @ q["sparse"].T).toarray().ravel()}
            candidates = {}
            for field, values in scores.items():
                for idx in np.argsort(-values)[:max(SEARCH_POOL, 9)]:
                    if field == "sparse" and values[idx] <= 0:
                        continue
                    row = candidates.setdefault(idx, dict(entity=chunks[idx], dense=0., sparse=0.))
                    row[field] = float(values[idx])
            top = [r["source"] for r in rank_hits(query, candidates, 3)]
            rank = top.index(target)+1 if target in top else 0
            writer.writerow([query, target, rank, *top, ms])
            print(rank, query, top[0], ms)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
