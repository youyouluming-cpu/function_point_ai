import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("FP_DATA_DIR", str(ROOT / "data"))).resolve()
DATABASE = DATA_DIR / "fp.sqlite3"
RULE_COLLECTION = "fp_rules_demo"
BGE_PATH = os.getenv("BGE_M3_PATH", r"D:\20261015AI全能开发\课件\大模型\大模型相关资料\bge-m3")
MILVUS_URL = os.getenv("MILVUS_URL", "http://192.168.10.150:19530")

# 文档切片参数，可用环境变量覆盖；需满足 0 <= CHUNK_OVERLAP < CHUNK_SIZE
CHUNK_SIZE = int(os.getenv("FP_CHUNK_SIZE", "600"))
CHUNK_OVERLAP = int(os.getenv("FP_CHUNK_OVERLAP", "80"))
MAX_CHUNKS = int(os.getenv("FP_MAX_CHUNKS", "2000"))
CHAPTER_LIMIT = int(os.getenv("FP_CHAPTER_LIMIT", "300"))
NUMBER_LIMIT = int(os.getenv("FP_NUMBER_LIMIT", "60"))

# 规范检索打分参数，可用环境变量覆盖
SEARCH_POOL = int(os.getenv("FP_SEARCH_POOL", "20"))
SEARCH_DENSE_WEIGHT = float(os.getenv("FP_SEARCH_DENSE_WEIGHT", "0.55"))
SEARCH_SPARSE_WEIGHT = float(os.getenv("FP_SEARCH_SPARSE_WEIGHT", "0.45"))
SEARCH_TITLE_WEIGHT = float(os.getenv("FP_SEARCH_TITLE_WEIGHT", "0.15"))

# 大模型配置：优先读取环境变量，其次项目根目录 .env（.env 已在 .gitignore 中）
def _load_dotenv(path):
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_dotenv(ROOT / ".env")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_API_BASE = os.getenv("OPENAI_API_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1")
LLM_DEFAULT_MODEL = os.getenv("LLM_DEFAULT_MODEL", "qwen-flash")
LLM_DEFAULT_TEMPERATURE = float(os.getenv("LLM_DEFAULT_TEMPERATURE", "0.1"))
LLM_TIMEOUT = float(os.getenv("FP_LLM_TIMEOUT", "120"))
LLM_MAX_TOKENS = int(os.getenv("FP_LLM_MAX_TOKENS", "4096"))
ANALYSIS_TOP_K = int(os.getenv("FP_ANALYSIS_TOP_K", "8"))
ANALYSIS_MAX_CHARS = int(os.getenv("FP_ANALYSIS_MAX_CHARS", "30000"))
ANALYSIS_PROMPT_CHARS = int(os.getenv("FP_ANALYSIS_PROMPT_CHARS", "12000"))
ANALYSIS_MAX_FILE = int(os.getenv("FP_ANALYSIS_MAX_FILE_MB", "10")) * 1024 * 1024
