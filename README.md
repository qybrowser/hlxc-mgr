# 智能运营工作台 · HLXC

**简体中文** | [English](README.en.md)

一个开源的多平台运营自动化工作台：在后台统一管理设备、平台账号和流程任务，由各台电脑上的桌面客户端在独立的指纹浏览器环境里执行。内置电商上架、商品同步、IM 智能客服、多平台稿件发布、评论拓客、招聘采集、拼多多申诉等流程，并可接入 DeepSeek、通义千问、Kimi 等大模型。

> 请在遵守各平台服务条款和所在地法律法规的前提下使用本项目。涉及登录、验证码、滑块的步骤由人工完成，本项目不做自动破解。

- [项目介绍](#项目介绍)
- [部署步骤](#部署步骤)
- [用 AI 帮你部署](#用-ai-帮你部署)
- [常见问题](#常见问题)
- [联系与讨论](#联系与讨论)

## 项目介绍

### 适合谁

- 同时运营多家网店、多个自媒体账号，需要批量上架、同步、发布和回复的个人或团队
- 想把重复的后台操作做成「流程模板」，交给多台电脑并行执行的开发者

### 主要功能

| 模块 | 说明 |
| --- | --- |
| 管理后台 | 设备、用户、平台账号、任务计划（手动、定时、固定间隔）、任务记录、业务数据、行业分类 |
| 桌面客户端 | 按设备领取任务，每个任务在独立子进程中运行，浏览器环境相互隔离 |
| 流程模板 | 每个流程一个目录（`apps/<分组>/<流程>`），带版本和源码摘要，可打包、升级、回退 |
| 大模型设置 | 在「系统管理 → 大模型设置」选择服务商并填写 Key，默认 DeepSeek。Key 只保存在服务端数据库，不写在源码里 |
| 业务分析 | 对采集到的数据做统计，可选让大模型给出带依据的结论 |

### 内置流程

| 流程 | 平台 |
| --- | --- |
| 电商商品上架、电商商品同步 | 闲鱼、淘宝、拼多多 |
| IM 智能客服（需配合 [agentServe](https://github.com/qybrowser/agent-serve)） | 闲鱼、拼多多 |
| 多平台稿件发布 | 小红书、抖音、微信公众号、今日头条、百家号、知乎、闲鱼 |
| 多平台拓客（评论意向识别） | 小红书、抖音 |
| BOSS 招聘信息采集、岗位关键词筛选 | BOSS 直聘 |
| 负体验申诉、订单清单核对、订单复核登记 | 拼多多 |

### 架构

```mermaid
flowchart LR
    Admin[管理后台 浏览器] --> Server[服务端 FastAPI]
    Server --> MySQL[(MySQL 8)]
    Server --> Redis[(Redis)]
    Server --> LLM[大模型 API]
    Client[桌面客户端 Windows] -- 领取任务 / 回传结果 --> Server
    Client --> Browser[启元指纹浏览器 内核]
```

| 目录 | 内容 |
| --- | --- |
| `server/` | 服务端：接口、调度、权限、管理后台页面 |
| `client/` | 桌面客户端：任务执行、浏览器启动、账号识别 |
| `apps/` | 流程模板 |
| `shared/ui/` | 两端共用的 Vue 3 页面 |
| `core/` | 公共模块（流程目录、浏览器协议、日志） |
| `tests/` | 自动化测试 |
| `docs/` | [详细手册](docs/manual.md)、[流程开发](docs/workflows.md)、[电商套件](docs/ecom-suite.md) |

## 部署步骤

以下步骤在一台 Windows 10/11 电脑上同时运行服务端和客户端。服务端也可以部署在 Linux 上，客户端目前只支持 Windows。

### 第 1 步：准备环境

| 软件 | 版本 | 用途 |
| --- | --- | --- |
| [Git](https://git-scm.com/) | 任意 | 下载源码 |
| [Python](https://www.python.org/downloads/) | 3.11 或更新 | 服务端和客户端 |
| [Node.js](https://nodejs.org/) | 22 或更新 | 构建管理界面 |
| MySQL | 8.x | 业务数据库 |
| Redis | 5 或更新 | 登录会话 |
| WebView2 运行时 | Windows 11 自带 | 客户端窗口 |

没有 MySQL 和 Redis 时，装好 [Docker Desktop](https://www.docker.com/products/docker-desktop/) 后在第 4 步用一条命令启动。

检查版本：

```powershell
git --version
python --version
node --version
```

### 第 2 步：下载源码

本项目和 [启元指纹浏览器](https://github.com/qybrowser/qiyuanbrowser) 的 SDK 需要放在**同一个上级目录**里：

```powershell
mkdir D:\hlxc; cd D:\hlxc
git clone https://github.com/qybrowser/hlxc-mgr.git
git clone https://github.com/qybrowser/qiyuanbrowser.git
cd hlxc-mgr
```

国内网络可以把第一个地址换成 Gitee 镜像 `https://gitee.com/usefullc/hlxc-mgr.git`。如果 SDK 放在别处，设置环境变量 `HLXC_QIYUAN_ROOT` 指向 qiyuanbrowser 目录。

### 第 3 步：安装依赖并构建界面

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
npm ci
npm run build
```

PowerShell 提示禁止运行脚本时，先执行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`。构建成功后会生成 `dist/ui`。

### 第 4 步：准备 MySQL 和 Redis

**方式 A：Docker（推荐试用）**

```powershell
docker compose -f deploy/docker-compose.yml up -d
```

**方式 B：自己安装的 MySQL 和 Redis**

先建一个名为 `hlxc_mgr` 的空库（库名固定）：

```sql
CREATE DATABASE hlxc_mgr CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 第 5 步：填写连接地址

连接信息放在本机的 `var/` 目录，这个目录不会提交到仓库：

```powershell
mkdir var -Force
Copy-Item deploy\db.url.example var\db.url
Copy-Item deploy\redis.url.example var\redis.url
```

用方式 B 时，按自己的账号密码修改两个文件：

- `var/db.url`：`mysql+pymysql://用户名:密码@127.0.0.1:3306/hlxc_mgr?charset=utf8mb4`（密码里的特殊字符需 URL 编码）
- `var/redis.url`：`redis://:密码@127.0.0.1:6379/0`，无密码写 `redis://127.0.0.1:6379/0`

也可以改用环境变量 `HLXC_DB_URL`、`HLXC_REDIS_URL`。

### 第 6 步：启动服务端

```powershell
python -m server
```

窗口显示 `管理后台 http://127.0.0.1:8765` 即启动成功，数据表会自动创建。之后的日志写入 `%APPDATA%\hlxc_mgr\logs\server.log`，窗口不再输出，保持窗口打开即可。

打开 <http://127.0.0.1:8765>，用户名 `admin`，初始密码在 `var/first-login.txt`。登录后到「系统管理」修改密码，然后删除这个文件。

可选设置：`HLXC_PORT` 改端口，`HLXC_HOST=0.0.0.0` 允许局域网访问（建议放在 HTTPS 反向代理之后）。

### 第 7 步：配置大模型

进入「系统管理 → 大模型设置」：

1. 服务商选 **DeepSeek**（默认），或通义千问、Kimi、智谱、豆包、硅基流动、OpenAI、Gemini、Claude、本机 Ollama、其他 OpenAI 兼容服务。
2. 在服务商控制台创建 API Key 并粘贴进来。DeepSeek 的 Key 在 <https://platform.deepseek.com/api_keys> 创建。
3. 模型名称按服务商控制台填写，访问海外服务可填写代理地址。
4. 点击「保存并测试」，提示「连接正常」即完成。

不配置大模型也能运行，只是文案生成、评论意向识别、申诉建议和 AI 分析不可用。

### 第 8 步：添加设备并启动客户端

1. 管理后台「设备管理 → 添加设备」，填写设备名，并设置这台设备的客户端用户名和密码。
2. 新开一个 PowerShell 窗口，进入项目目录后启动客户端：

   ```powershell
   .\.venv\Scripts\Activate.ps1
   python -m client --server http://127.0.0.1:8765
   ```

3. 在弹出的窗口里用刚才的客户端用户名和密码登录。管理后台显示设备「在线」即连通。

没有图形界面时可使用 `python -m client --server http://127.0.0.1:8765 --headless`。

### 第 9 步：准备浏览器内核

流程在启元浏览器内核中运行。打开 [qiyuanbrowser Releases](https://github.com/qybrowser/qiyuanbrowser/releases)，在 Assets 里下载 Chromium 内核压缩包，解压到：

```text
%APPDATA%\hlxc_mgr\client\<内核版本号>\chrome.exe
```

新建账号环境默认使用 Chromium `150.0.7871.115`，内核版本号要与之一致。已安装启元指纹浏览器的电脑会自动复用 `%APPDATA%\Qiyuan\client` 中相同版本的内核。

### 第 10 步：跑通第一个任务

1. 「账号管理」添加平台账号，分配给刚才的设备，点「打开」在浏览器里**手动登录**。
2. 「流程模板」选择流程（第一次建议用不需要登录的「订单清单核对」），填写参数，创建任务。
3. 「任务管理」点击「立即运行」，在「任务记录」查看进度，在「业务数据」查看结果。

### 第 11 步：运行测试（可选）

```powershell
python -m unittest discover -s tests -t .
```

部分测试需要本机 Chrome，可设置 `HLXC_TEST_CHROME` 为 chrome.exe 路径，否则自动跳过。

### 可选：接入 IM 智能客服

「IM 智能客服」流程调用 [agentServe 电商智能客服](https://github.com/qybrowser/agent-serve) 生成回复。部署 agentServe 后，在其「系统设置 → API Key」创建 Key，然后在本项目的 `var/agentserve.env` 写入：

```text
AGENTSERVE_URL=http://127.0.0.1:8001
AGENTSERVE_API_KEY=你的 Key
```

重启服务端生效。

## 用 AI 帮你部署

把下面这段话发给 Claude Code、Cursor、Trae 等能操作本机终端的 AI 编程助手：

```text
请帮我在这台 Windows 电脑上部署「智能运营工作台 HLXC」：
仓库 https://github.com/qybrowser/hlxc-mgr ，按 README.md 的「部署步骤」从第 1 步做到第 8 步。
要求：
1. 每一步先检查是否已完成，缺少软件时告诉我去哪里下载，不要擅自卸载或覆盖已有的 MySQL、Redis。
2. 数据库连接写到 var/db.url 和 var/redis.url，不要把密码写进源码。
3. 启动服务端后打开 http://127.0.0.1:8765 ，告诉我初始密码文件的位置。
4. 大模型 Key 由我自己在「系统管理 → 大模型设置」填写，你不要读取或打印。
5. 遇到报错先看 %APPDATA%\hlxc_mgr\logs 下的日志，再告诉我原因和解决办法。
```

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 启动提示「服务端需要独立的 MySQL hlxc_mgr 库」 | 检查 `var/db.url`，库名必须是 `hlxc_mgr`，并确认 MySQL 已启动 |
| 启动时报 Redis 连接错误 | 检查 Redis 是否启动，以及 `var/redis.url` 的密码 |
| 打开 8765 端口是空白页或 404 | 没有执行 `npm run build`，或构建失败 |
| 提示「请在服务端配置 HLXC_QIYUAN_ROOT」 | qiyuanbrowser 没有和本项目放在同一上级目录 |
| 提示「未配置大模型」或「AI 调用失败」 | 到「系统管理 → 大模型设置」填写 Key 并点「保存并测试」 |
| 打开账号时提示缺少内核 | 按第 9 步放置内核，版本号要一致 |
| 页面要求登录、出现验证码或滑块 | 在弹出的浏览器窗口里手动完成，任务会等待约 165 秒 |

日志位置：`%APPDATA%\hlxc_mgr\logs\server.log` 和 `client.log`。更多说明见[详细手册](docs/manual.md)。

## 联系与讨论

- 问题反馈和功能建议：[GitHub Issues](https://github.com/qybrowser/hlxc-mgr/issues)
- 使用经验和想法交流：[GitHub Discussions](https://github.com/qybrowser/hlxc-mgr/discussions)
- 国内镜像：[Gitee](https://gitee.com/usefullc/hlxc-mgr)，内容与本仓库同步
- 提交问题时请附上 Windows 和 Python 版本、复现步骤，以及日志中相关的几行（请先删去账号、Key 等隐私信息）。
- 也可以扫码加作者微信交流：

<img src="docs/images/wechat.jpg" alt="作者微信二维码" width="180">

欢迎提交 Pull Request。新增流程的方法见[流程开发](docs/workflows.md)。

## 许可证

[Apache License 2.0](LICENSE)
