# 智能功能点度量平台 0.1

解压到指定的 code 目录，确保 start.cmd 位于 code\function_point_ai 下。双击 start.cmd，保留终端，服务就绪后会自动打开首页。若浏览器没有弹出，请访问 http://127.0.0.1:8010/ 。按 Ctrl+C 停止。

启动脚本优先使用同一课程目录下掌柜智库的虚拟环境。其他位置可用 Python 3.12 创建虚拟环境，激活后执行 python -m pip install -r requirements.txt 和 python main.py。

在项目根目录运行 python -m unittest discover -s tests。SQLite 数据默认保存在 data/fp.sqlite3，可通过 FP_DATA_DIR 指定独立目录。首版仅初始化项目表并提供状态页与健康检查，未连接向量库和大模型。

## 规范导入

启动后访问 http://127.0.0.1:8010/rules ，在 PMO 演示模式填写元数据并导入模拟规范，展开预览后发布。仅支持本地演示，X-Role 请求头不能用于真实鉴权。BGE_M3_PATH 和 MILVUS_URL 默认使用本机课程环境配置，可通过环境变量覆盖。仅写入 fp_rules_demo。使用已有虚拟环境，保持掌柜智库依赖不变。

独立测试运行 python -m unittest discover -s tests -p test_rules.py -v。显式设置环境变量 FP_REAL_TEST=1 会加载本地模型并在独立集合写入模拟向量，SQLite 使用临时目录。后续检索必须限定当前活动任务 ID，排除测试、失败和历史版本。当前不自动清理向量。
