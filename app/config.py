import os
from pathlib import Path

from dotenv import load_dotenv

# 注意：app/__init__.py 在 import 本模块之后才调用 load_dotenv()，
# 因此必须在这里先加载 .env，保证下面的环境变量在模块级读取时已生效。
load_dotenv()

DB_URI = os.getenv("DB_URI", "postgresql://postgres:root@127.0.0.1:5432/deepagents")
SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "python:3.12")

# 本地技能目录：Agent 的 /skills/ 虚拟路由映射到这里（FilesystemBackend）
LOCAL_SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"

MODEL_NAME = "deepseek:deepseek-v4-flash"

SANDBOX_IDLE_TIMEOUT = 10 * 60
SANDBOX_CLEANUP_INTERVAL = 60
