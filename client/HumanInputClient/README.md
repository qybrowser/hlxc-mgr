# HumanInputClient

本目录由 pdd_apply_mgr 的 Windows 组件迁入。当前工程由 client/humaninput.py 在选择前台滚轮时以 --managed 模式按需启动，使用单次令牌，关闭 MIME。前台校验标记使用 HLXC 前缀。发布步骤以项目根目录 README 为准。下文为原组件的独立工具参考，可选模型和大体积已编译运行库未打包。

Windows WPF application targeting .NET 8. Open `HumanInputClient.sln` in Visual Studio 2022
with the .NET 8 SDK and the **.NET desktop development** workload.

The reusable input methods are in `Services/InputAutomationService.cs`:

- `ClickMouseAsync(left, top, width, height, button)` picks a random point inside a freshly measured screen-space target rectangle, moves there, and clicks. Use width/height of 1 for a single point.
- `MoveMouseAsync(x, y)` replays a human trajectory to the target (see below).
- `ScrollMouseAsync(x, y, notches)` scrolls up for positive values and down for negative values.
- `TypeTextAsync(text, useClipboard)` types the supplied text, or clipboard text when enabled and the supplied text is empty.
- `PlanPathAsync(x, y)` / `PlanTyping(text)` return the trajectory or keystroke schedule without sending anything.

Keyboard events go to the currently focused desktop control. Text input does not press Enter
or submit a form. Coordinates are screen pixels.

## Human-shaped input

Movement and typing are generated, not parameterised by hand:

- **Mouse.** `Services/HumanMousePath.cs` asks the MIME trajectory engine for a path between the
  cursor and the target, then replays the returned `{x, y, delay}` samples on a millisecond clock
  (`Services/HumanTiming.cs`). The engine is `mime\mime_engine.exe` — the MIME-mouse model packed
  with PyInstaller, no Python needed; `Services/MimeEngineHost.cs` starts it on demand and ends it
  with the client (Job Object, so a crash cannot leave a 650 MB process behind). Without the exe,
  or on moves shorter than 44 px, the built-in generator takes over: minimum-jerk speed profile, a
  bow off the straight line, low-pass hand tremor and exact zero-displacement stalls. Clicks add a
  hover settle, an occasional one-pixel pre-press correction and a timed press/release hold.
- **Keyboard.** `Services/HumanTypist.cs` is a port of the HumanTyping project
  (`humantyping/typer.py`): per-character intervals from the requested WPM with word difficulty,
  bigram and key-distance modulation, space and punctuation pauses, fatigue drift, neighbour-key
  typos, anticipation swaps and the backspace reaction that follows a noticed mistake. Each
  keystroke sends key-down, a 20–115 ms hold, then key-up. CJK text gets pinyin-composition
  timing with a pause at each pseudo-word boundary.

Trajectory source precedence: `HUMANINPUT_MIME_URL` (an explicit URL, or `auto`/`bundled` for the
packed engine, or `off`/`none`/`0` to disable it) → `mime\mime_engine.exe` → the `MimeUrl`
setting (`mime_sidecar.py` you started yourself). Per-request overrides (`path`, `wpm`,
`errorRate`, `allowTypos`, `seed`) are accepted by the endpoints below.

## The packed engine

`mime\` holds the engine, its runtime and the model weights; `mime\build.ps1` rebuilds it from
a sibling `MIME-mouse` checkout and `mime\README.md` documents the layout and timings. It is not
part of the dotnet build — copy the whole `mime\` folder next to a published exe:

```powershell
Copy-Item -Recurse .\mime "$publish\mime"
```

Useful commands when debugging:

```powershell
.\mime\mime_engine.exe --health                       # model ready?
.\mime\mime_engine.exe --serve --port 9021            # run it by hand
.\mime\mime_engine.exe --once 200 600 900 300         # one path, cold start ~5 s
```

## Local HTTP API

The UI automatically starts an HTTP service on `127.0.0.1` when the app opens; the default port
is `9009`. Port and access token are saved in `%APPDATA%/HumanInputClient/settings.json`. The
token is entered manually and defaults to empty. An empty token disables token validation; when
configured, send it in the `X-Agent-Token` request header.

All request bodies are JSON. Click coordinates are chosen randomly inside the supplied screen
rectangle. The desktop client should measure an element's current bounding box each time and
convert it to screen pixels before calling the API.

| Method | Endpoint | JSON body |
| --- | --- | --- |
| GET | `/health` | No body; no token required |
| POST | `/api/v1/window/activate` | `{"processId":1234}` |
| POST | `/api/v1/mouse/click` | `{"x":500,"y":300,"width":140,"height":48,"button":"left"}` |
| POST | `/api/v1/mouse/move` | `{"x":800,"y":500}` |
| POST | `/api/v1/mouse/glide` | Same as `move`; both accept an optional `path` |
| POST | `/api/v1/mouse/preview` | `{"x":800,"y":500}` — returns the trajectory without moving |
| POST | `/api/v1/mouse/scroll` | `{"x":800,"y":500,"notches":3}` |
| POST | `/api/v1/keyboard/type` | `{"text":"在的","useClipboard":false}` |
| POST | `/api/v1/keyboard/preview` | `{"text":"hello","wpm":60}` — returns the keystroke plan |

`path` is `[{"x":800,"y":500,"delay":8}, ...]` (screen pixels, delay in ms before that sample;
2–4000 entries) and replaces the server-side trajectory source for that one request.
`preview` responses carry `source` (`model` or `builtin`), `count`, `durationMs` and `points`;
the keyboard preview also reports `backspaces`, `result` and `matches`.

The activation endpoint restores and foregrounds a visible top-level window owned by the
supplied PID, and returns an error if Windows does not foreground that process. `notches` is
positive for up and negative for down. For clipboard typing, send an empty or
omitted `text` and `useClipboard: true`. Include the token header only when one is configured.
Example:

```powershell
$token = "paste-token-from-the-app"
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:9009/api/v1/mouse/move `
  -Headers @{ "X-Agent-Token" = $token } `
  -ContentType "application/json" `
  -Body '{"x":800,"y":500}'
```

## Build and publish

Build from Visual Studio with **Build > Build Solution** or from a terminal:

```powershell
dotnet build .\HumanInputClient.sln -c Release
```

To create a self-contained Windows x64 single-file package, choose the `WinX64` publish
profile in Visual Studio, or run:

```powershell
dotnet publish .\HumanInputClient.csproj -c Release -p:PublishProfile=WinX64
```

The publish output goes to `bin\Release\net8.0-windows\win-x64\publish\`. The HTTP server
and port are configured in the app; there is no separate server project.
