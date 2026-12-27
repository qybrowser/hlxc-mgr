# mime/ — 打包好的 MIME-mouse 轨迹引擎

`mime_engine.exe` 是 同级 MIME-mouse 项目的 `generate()` 用 PyInstaller（onedir）
打成的可执行文件，客户端 `InputAutomationService` 直接调用它，不需要装 Python、torch 或任何
虚拟环境。

## 目录结构

```
mime/
  mime_engine.exe        入口（47 MB）
  _internal/             torch / numpy 等运行时（490 MB，2814 个文件）
  models/                权重，可替换，不必重新打包
    event_ar_hm_mlp.pt     85 MB  自回归事件模型
    firsthead_q2.pt        6 MB   首个事件模型
    duration_pool.npy      19 MB  人类时长分布
  mime_engine.py         源码（也是打包入口）
  build.ps1              重新打包脚本
```

整包 647 MB（exe 47 + `_internal` 490 + `models` 110）。`dist/`、`build/` 是 PyInstaller 的
中间产物（约 690 MB），打包完可以直接删。

C# 侧只认 `mime\mime_engine.exe`：`MimeEngineHost.Locate()` 从 `AppContext.BaseDirectory`
向上找 6 层（开发布局 `bin\Release\net8.0-windows` 和发布布局都能命中），也可以用环境变量
`HUMANINPUT_MIME_ENGINE` 直接指定。

## 四种调用方式

```powershell
# 1) 常驻服务（客户端用这个：启动时拉起，退出时用 Job Object 一起结束）
mime_engine.exe --serve --port 9021

# 2) 管道模式：每行一个 JSON 请求，每行一个 JSON 响应；首行上报就绪
mime_engine.exe --stdin

# 3) 一次性 CLI（冷启动 ~5 s，只适合脚本/调试，不适合每次点击）
mime_engine.exe --once 200 600 900 300

# 4) 自检
mime_engine.exe --health
```

请求/响应与 `generate.py` 同构：

```json
{"startX":200,"startY":600,"endX":900,"endY":300}
{"ok":true,"source":"mime","points":[{"x":200.0,"y":600.0,"delay":0.0}, ...]}
```

`delay` 是移动到该点前等待的毫秒数。

## 实测（本机，CPU）

| 场景 | 耗时 |
| --- | --- |
| 冷启动到 ready（`--health`） | 4.1 s |
| `--once` 一条轨迹（含冷启动） | 5.3 s |
| 常驻后单条轨迹 | 0.3–2.5 s（随采样长度） |
| 常驻进程内存 | 约 410 MB |

所以**必须常驻**：一次点击一个进程的话，每次都要付 4 s 加载费。

## 重新打包

```powershell
cd client\HumanInputClient\mime
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1 -Clean
```

依赖：`MIME-mouse\.venv` 里装了 `pyinstaller`（`python -m pip install pyinstaller`）。
`build.ps1` 会把 MIME-mouse 的 `generate`/`models` 代码打进包，权重单独复制到 `models/`，
所以换权重不用重打包。

## 发布注意

`dotnet publish` 不会自动带上这个目录（650 MB，也不该塞进 dotnet 构建）。发布时手动把整个
`mime\` 复制到 publish 输出旁边：

```powershell
Copy-Item -Recurse .\mime "$publish\mime"
```

`HUMANINPUT_MIME_URL=off` 可以完全关掉引擎，客户端退回内置轨迹生成器。
