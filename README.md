# Buffett Assistant

Deep Agents + FastAPI 的本地应用。依赖三个进程：

| 组件 | 地址 | 由谁启动 |
|---|---|---|
| 应用（uvicorn） | http://127.0.0.1:8089 | `.venv/Scripts/python.exe main.py` |
| PostgreSQL | 127.0.0.1:15432 | `docker compose up -d postgres` |
| OpenSandbox server | 127.0.0.1:8080 | `docker compose up -d opensandbox-server` |

## 快速开始

```bash
# 1. 依赖服务（Postgres + 沙箱服务）
docker compose up -d
docker compose ps            # 两个服务都应为 running / healthy

# 2. 环境变量
cp .env.example .env         # 填入 DEEPSEEK_API_KEY

# 3. 应用（Python 3.11）
.venv/Scripts/python.exe main.py
# -> http://127.0.0.1:8089
```

启动日志正常时包含：

```
Initializing database connections...
SandboxManager: sandbox available, starting cleanup thread.
Application started successfully.
```

如果看到 `Sandbox unavailable, running in degraded mode (no code execution)`，
说明 `opensandbox-server` 没起来或不可达：`curl http://127.0.0.1:8080/docs`。

## 说明

- **Postgres 凭据**：用户 `postgres` / 密码 `root` / 库 `deepagents`，与 `.env` 里的 `DB_URI` 对应。
- **沙箱**：`opensandbox-server` 通过挂载的 `/var/run/docker.sock` 在宿主机上创建沙箱容器，
  端口从 40000–60000 里分配，只发布在 `127.0.0.1` 上。
  首次启动会拉取 `python:3.12`、`opensandbox/execd` 镜像。
- **镜像拉不动**（国内网络）：改 `docker-compose.yml` 里注释掉的阿里云镜像地址，
  或在 Docker Desktop → Settings → Docker Engine 里配置 `registry-mirrors`。
- **鉴权**：默认 `server.api_key` 为空（本地开发），容器内以 `OPENSANDBOX_INSECURE_SERVER=YES`
  跳过交互确认。对外开放时请在 `opensandbox-config` 里设置 `api_key`，并同步 `.env` 的
  `OPEN_SANDBOX_API_KEY`。
- **应用容器化**：如果把应用也放进容器，需把 `[docker].host_ip` 改成 `host.docker.internal`，
  `publish_host` 改成 `0.0.0.0`。

## 目录

```
app/          FastAPI 应用、Agent 装配、sandbox 管理
prompts/      Prompt 模板
skills/       本地技能目录（映射到 Agent 的 /skills/）
static/       前端页面
tools/        自定义工具
```

## 常见问题

- **`No Python at 'C:\Users\user\...'`**：`.venv/pyvenv.cfg` 的 `home` 指向了别的机器上的解释器，
  改成自己机器的 3.11 安装路径即可（本项目当前指向 `D:\ProgramFiles(x86)\Python311`）。
- **启动卡在 `Initializing database connections...`**：Postgres 没起来，`docker compose up -d postgres`。
