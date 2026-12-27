# HLXC Operations Workbench

[简体中文](README.md) | **English**

An open-source workbench for automating operations across many platforms. From one admin console you manage devices, platform accounts and workflow tasks; a desktop client on each PC runs them inside isolated fingerprint-browser profiles. Built-in workflows cover e-commerce listing and sync, IM customer service, multi-platform posting, comment lead finding, recruitment data collection and Pinduoduo appeals, with DeepSeek, Qwen, Kimi and other LLMs as the AI backend.

> Use this project only in line with each platform's terms of service and your local laws. Logins, captchas and sliders are always left to a person; nothing here solves them automatically.

- [Introduction](#introduction)
- [Deployment](#deployment)
- [Deploy with an AI assistant](#deploy-with-an-ai-assistant)
- [Troubleshooting](#troubleshooting)
- [Community](#community)

## Introduction

### Who it is for

- People or teams running several online shops or social accounts who need bulk listing, syncing, posting and replying
- Developers who want to turn repetitive back-office work into workflow templates that several PCs run in parallel

### Features

| Part | What it does |
| --- | --- |
| Admin console | Devices, users, platform accounts, schedules (manual, one-off, interval), run history, business data, industry tags |
| Desktop client | Claims tasks for its device; each task runs in its own subprocess, each account in its own browser profile |
| Workflow templates | One folder per workflow (`apps/<group>/<name>`), versioned with a source digest; pack, upgrade and roll back |
| LLM settings | 系统管理 → 大模型设置 (System → LLM settings): pick a provider and paste a key; DeepSeek by default. The key is stored only in the server database, never in source |
| Insights | Statistics over collected data, optionally explained by the LLM with cited evidence |

### Built-in workflows

| Workflow | Platforms |
| --- | --- |
| Product listing, product sync | Xianyu, Taobao, Pinduoduo |
| IM customer service (with [agentServe](https://github.com/qybrowser/agent-serve)) | Xianyu, Pinduoduo |
| Multi-platform posting | Xiaohongshu, Douyin, WeChat Official Accounts, Toutiao, Baijiahao, Zhihu, Xianyu |
| Lead finding from comments | Xiaohongshu, Douyin |
| Recruitment collection, job keyword filter | BOSS Zhipin |
| Bad-experience appeals, order checks | Pinduoduo |

The UI is in Chinese.

### Architecture

```mermaid
flowchart LR
    Admin[Admin console in a browser] --> Server[Server FastAPI]
    Server --> MySQL[(MySQL 8)]
    Server --> Redis[(Redis)]
    Server --> LLM[LLM API]
    Client[Desktop client Windows] -- claims tasks / reports results --> Server
    Client --> Browser[Qiyuan fingerprint browser kernel]
```

| Folder | Contents |
| --- | --- |
| `server/` | API, scheduler, permissions, admin console pages |
| `client/` | Task execution, browser launch, account identification |
| `apps/` | Workflow templates |
| `shared/ui/` | Vue 3 pages used by both sides |
| `core/` | Shared modules (workflow catalog, browser protocols, logging) |
| `tests/` | Automated tests |
| `docs/` | [Manual](docs/manual.md), [workflow development](docs/workflows.md), [e-commerce suite](docs/ecom-suite.md) (Chinese) |

## Deployment

These steps run the server and the client on one Windows 10/11 PC. The server also runs on Linux; the client is Windows-only for now.

### Step 1: Install the prerequisites

| Software | Version | Used for |
| --- | --- | --- |
| [Git](https://git-scm.com/) | any | getting the source |
| [Python](https://www.python.org/downloads/) | 3.11 or later | server and client |
| [Node.js](https://nodejs.org/) | 22 or later | building the web UI |
| MySQL | 8.x | business database |
| Redis | 5 or later | login sessions |
| WebView2 runtime | included in Windows 11 | client window |

If you don't have MySQL and Redis, install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start both with one command in step 4.

Check the versions:

```powershell
git --version
python --version
node --version
```

### Step 2: Get the source

This project and the SDK of [Qiyuan fingerprint browser](https://github.com/qybrowser/qiyuanbrowser) must sit in the **same parent folder**:

```powershell
mkdir D:\hlxc; cd D:\hlxc
git clone https://github.com/qybrowser/hlxc-mgr.git
git clone https://github.com/qybrowser/qiyuanbrowser.git
cd hlxc-mgr
```

In mainland China you can use the Gitee mirror `https://gitee.com/usefullc/hlxc-mgr.git` for the first one. If the SDK lives elsewhere, set `HLXC_QIYUAN_ROOT` to the qiyuanbrowser folder.

### Step 3: Install dependencies and build the UI

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
npm ci
npm run build
```

If PowerShell refuses to run scripts, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` first. A successful build creates `dist/ui`.

### Step 4: Start MySQL and Redis

**Option A: Docker (easiest for a trial)**

```powershell
docker compose -f deploy/docker-compose.yml up -d
```

**Option B: your own MySQL and Redis**

Create an empty database named `hlxc_mgr` (the name is fixed):

```sql
CREATE DATABASE hlxc_mgr CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### Step 5: Write the connection settings

They live in the local `var/` folder, which is never committed:

```powershell
mkdir var -Force
Copy-Item deploy\db.url.example var\db.url
Copy-Item deploy\redis.url.example var\redis.url
```

With option B, edit both files to match your own credentials:

- `var/db.url`: `mysql+pymysql://USER:PASSWORD@127.0.0.1:3306/hlxc_mgr?charset=utf8mb4` (URL-encode special characters in the password)
- `var/redis.url`: `redis://:PASSWORD@127.0.0.1:6379/0`, or `redis://127.0.0.1:6379/0` without a password

The environment variables `HLXC_DB_URL` and `HLXC_REDIS_URL` work too.

### Step 6: Start the server

```powershell
python -m server
```

The window prints `管理后台 http://127.0.0.1:8765` once it is up and tables are created automatically. Further logs go to `%APPDATA%\hlxc_mgr\logs\server.log`; keep the window open. Open <http://127.0.0.1:8765> and sign in as `admin`; the initial password is in `var/first-login.txt`. Change it under 系统管理 (System), then delete that file.

Optional: `HLXC_PORT` changes the port, and `HLXC_HOST=0.0.0.0` allows LAN access (put it behind an HTTPS reverse proxy).

### Step 7: Configure the LLM

Open 系统管理 → 大模型设置 (System → LLM settings):

1. Choose **DeepSeek** (default), or Qwen, Kimi, Zhipu GLM, Doubao, SiliconFlow, OpenAI, Gemini, Claude, a local Ollama, or any OpenAI-compatible service.
2. Create an API key in the provider's console and paste it. DeepSeek keys are at <https://platform.deepseek.com/api_keys>.
3. Fill in the model name from the provider's console. For providers abroad you can set a proxy.
4. Click 保存并测试 (Save and test). 连接正常 means it works.

Everything else runs without an LLM; only copywriting, comment intent detection, appeal suggestions and AI insights need it.

### Step 8: Add a device and start the client

1. In the admin console, 设备管理 → 添加设备 (Devices → Add): give the device a name and set its client username and password.
2. In a new PowerShell window, in the project folder:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   python -m client --server http://127.0.0.1:8765
   ```

3. Sign in with that client username and password. The device shows as online in the admin console.

Without a desktop session, use `python -m client --server http://127.0.0.1:8765 --headless`.

### Step 9: Install a browser kernel

Workflows run inside the Qiyuan browser kernel. Download a Chromium kernel archive from the Assets of [qiyuanbrowser Releases](https://github.com/qybrowser/qiyuanbrowser/releases) and extract it to:

```text
%APPDATA%\hlxc_mgr\client\<kernel version>\chrome.exe
```

New account profiles use Chromium `150.0.7871.115` by default, so the version folder must match. PCs with the Qiyuan browser installed reuse the same version from `%APPDATA%\Qiyuan\client` automatically.

### Step 10: Run your first task

1. 账号管理 (Accounts): add a platform account, assign it to the device and click 打开 (Open) to **sign in by hand** in the browser.
2. 流程模板 (Templates): pick a workflow (订单清单核对, the order checklist, needs no login and is a good first try), fill in the parameters and create a task.
3. 任务管理 (Tasks): click 立即运行 (Run now). Follow progress in 任务记录 (Runs) and see results in 业务数据 (Data).

### Step 11: Run the tests (optional)

```powershell
python -m unittest discover -s tests -t .
```

Some tests need Chrome: set `HLXC_TEST_CHROME` to chrome.exe, otherwise they are skipped.

### Optional: IM customer service

The IM 智能客服 workflow asks [agentServe](https://github.com/qybrowser/agent-serve) for replies. Deploy agentServe, create a key under its 系统设置 → API Key, then put this in `var/agentserve.env` here and restart the server:

```text
AGENTSERVE_URL=http://127.0.0.1:8001
AGENTSERVE_API_KEY=your key
```

## Deploy with an AI assistant

Paste this into Claude Code, Cursor or any AI coding assistant that can use your terminal:

```text
Please deploy the HLXC Operations Workbench on this Windows PC:
repository https://github.com/qybrowser/hlxc-mgr , following steps 1 to 8 of "Deployment" in README.en.md.
Rules:
1. Check whether each step is already done. If software is missing, tell me where to download it; never uninstall or overwrite an existing MySQL or Redis.
2. Put database settings in var/db.url and var/redis.url, never in source code.
3. After the server starts, open http://127.0.0.1:8765 and tell me where the initial password file is.
4. I will enter the LLM key myself under System → LLM settings; do not read or print it.
5. On errors, read the logs in %APPDATA%\hlxc_mgr\logs first, then tell me the cause and the fix.
```

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| 服务端需要独立的 MySQL hlxc_mgr 库 at startup | Check `var/db.url`: the database must be `hlxc_mgr` and MySQL must be running |
| Redis connection error at startup | Check that Redis is running and the password in `var/redis.url` |
| Blank page or 404 on port 8765 | `npm run build` was not run or failed |
| 请在服务端配置 HLXC_QIYUAN_ROOT | qiyuanbrowser is not in the same parent folder |
| 未配置大模型 or AI 调用失败 | Enter a key under System → LLM settings and click Save and test |
| Missing kernel when opening an account | Install the kernel as in step 9 with the matching version |
| Login, captcha or slider in the browser | Complete it by hand in that window; the task waits about 165 seconds |

Logs: `%APPDATA%\hlxc_mgr\logs\server.log` and `client.log`. See the [manual](docs/manual.md) for more.

## Community

- Bugs and feature requests: [GitHub Issues](https://github.com/qybrowser/hlxc-mgr/issues)
- Questions and ideas: [GitHub Discussions](https://github.com/qybrowser/hlxc-mgr/discussions)
- Mirror for mainland China: [Gitee](https://gitee.com/usefullc/hlxc-mgr), kept in sync
- When reporting a problem, include your Windows and Python versions, the steps to reproduce and the relevant log lines (remove accounts, keys and other private data first).
- Or scan to add the author on WeChat:

<img src="docs/images/wechat.jpg" alt="Author's WeChat QR code" width="180">

Pull requests are welcome. See [workflow development](docs/workflows.md) to add a workflow.

## License

[Apache License 2.0](LICENSE)
