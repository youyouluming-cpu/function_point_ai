# 智能功能点度量平台 0.1

先看[技术栈与前后端启动说明](docs/技术栈.md)，再读[项目骨架与代码导读](docs/项目骨架与代码导读.md)，函数入参与返回值详见[函数级技术文档](docs/函数级技术文档.md)。

解压到指定的 code 目录，确保 start.cmd 位于 code\function_point_ai 下。双击 start.cmd，保留终端，服务就绪后会自动打开首页。若浏览器没有弹出，请访问 http://127.0.0.1:5173/ 。按 Ctrl+C 停止。

启动脚本优先使用同一课程目录下掌柜智库的虚拟环境。其他位置可用 Python 3.12 创建虚拟环境，激活后执行 python -m pip install -r requirements.txt 和 python launch.py。

在项目根目录运行 python -m unittest discover -s tests。SQLite 数据默认保存在 data/fp.sqlite3，可通过 FP_DATA_DIR 指定独立目录。首版仅初始化项目表并提供状态页与健康检查，未连接向量库和大模型。

## 规范导入

启动后访问 http://127.0.0.1:5173/rules ，在 PMO 演示模式填写元数据并导入模拟规范，展开预览后发布。仅支持本地演示，X-Role 请求头不能用于真实鉴权。BGE_M3_PATH 和 MILVUS_URL 默认使用本机课程环境配置，可通过环境变量覆盖。仅写入 fp_rules_demo。使用已有虚拟环境，保持掌柜智库依赖不变。

独立测试运行 python -m unittest discover -s tests -p test_rules.py -v。显式设置环境变量 FP_REAL_TEST=1 会加载本地模型并在独立集合写入模拟向量，SQLite 使用临时目录。后续检索必须限定当前活动任务 ID，排除测试、失败和历史版本。当前不自动清理向量。

## 规范检索

发布规范后访问 http://127.0.0.1:5173/search ，输入需求描述或关键词，检索全部当前已生效规范并只展示最相关的一条条文，返回所属规范、原文、编号与出处。同一名称的规范只有最新发布的版本生效，不同名称的规范可同时生效。检索需要 BGE-M3 模型和 Milvus 可用；没有活动规范或检索过程中活动集合变化时会给出提示，请先发布规范或重新检索。切片参数在 config/settings.py 中配置（FP_CHUNK_SIZE、FP_CHUNK_OVERLAP、FP_MAX_CHUNKS 等环境变量可覆盖）；调整切片规则或向量化逻辑后，运行 `python scripts/reindex_rules.py` 可重建已有规范的向量，加 `--source-dir 规范文件目录` 可按当前切片参数重新切分。

## 需求分析

大模型密钥与地址放在项目根目录 `.env`（已在 .gitignore 中，不会提交），可配置项：`OPENAI_API_KEY`、`OPENAI_API_BASE`、`LLM_DEFAULT_MODEL`、`LLM_DEFAULT_TEMPERATURE`。启动后访问 http://127.0.0.1:5173/analysis ，填写项目名称、需求名称，粘贴需求文本或上传 MD/TXT/DOCX/PDF 需求文档，点击“开始分析”。后台会从当前生效规范中检索相关条文，调用大模型识别候选功能点（类型、描述、数据组、RET/FTR/DET、复杂度、UFP、依据条文、置信度、待确认问题），完成后可在页面修改名称、类型、复杂度、计数与 UFP 并保存复核结果。测试用需求文档位于 docs/需求测试文档 目录。

