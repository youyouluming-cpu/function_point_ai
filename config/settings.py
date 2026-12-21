import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("FP_DATA_DIR", str(ROOT / "data"))).resolve()
DATABASE = DATA_DIR / "fp.sqlite3"
RULE_COLLECTION = "fp_rules_demo"
BGE_PATH = os.getenv("BGE_M3_PATH", r"D:\20261015AI全能开发\课件\大模型\大模型相关资料\bge-m3")
MILVUS_URL = os.getenv("MILVUS_URL", "http://192.168.10.150:19530")
