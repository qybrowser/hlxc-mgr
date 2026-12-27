# 开发独立流程模板

以 BOSS 的职位摘要流程为例，先在开发目录运行下面的命令。示例名称可换成自己的名称，已有目录不会被覆盖。

```powershell
python -m tools.modules new boss.job_summary --name "职位摘要"
python -m tools.modules check
```

新目录是 `apps/boss/job_summary/`。生成的示例只回传输入关键词，可先用测试账号确认执行和入库。之后按需要扩展。

| 需求 | 修改位置 |
| --- | --- |
| 参数、展示名、版本、超时和登录要求 | `app.json` |
| 业务入口 | `worker/main.py` 的 `execute(job)` |
| 页面读取、字段映射和业务规则 | 在该流程的 `worker/` 下分别建文件，用相对导入 |
| 自定义结果页 | `frontend/Records.vue` 接收 `records`，可参考 `apps/boss/recruitment/frontend` |
| 关系表、增量入库、去重和回调 | 可选的 `server/workflows/boss/job_summary.py` |

## 流程模板图标

卡片按 `app.json` 中的 `platforms` 匹配 `shared/ui/platform-icons/<平台编码>.png` 或同名 ICO。新平台添加图标后重新构建前端即可。缺失或加载失败时显示平台名称的首字。图标来源记录在该目录的 README 中。

默认并排显示模板关联的平台。需要区分平台能力时，可参考 `apps/media/drafts/frontend/platforms.json`，用 `primary` 指定主图标，`secondaryLabel` 标注其他平台的用途。稿件发布的账号选择也读取该文件，扩展在线发布前请同步检查流程和服务端校验。

## 业务数据分页

两端的业务数据页与上游记录选择器使用同一个分页接口。例如 `GET /api/records/boss.recruitment?page=1&page_size=20&view=companies`。页码从 1 开始，每页 1 至 100 项，默认 20。接口返回 `items`、`page`、`page_size`、`total`、`pages`、`meta`。超过末页会回到最后一页，空结果返回第 1 页和 0 条。省略两个分页参数时为旧客户端保留最多 500 条的数组响应。单次任务回传条数限制独立生效。

- 通用表无需编写分页代码。自定义 `frontend/Records.vue` 接收本页 `records` 和全量筛选统计 `meta`。筛选变更时发出 `filter` 事件，携带完整筛选条件。改判等操作完成后发出 `reload` 刷新本页。
- 自定义服务端适配器可实现 `record_filters(conn, stmt, query)`，返回过滤后的查询、分组键元组及统计字典。必须在传入的授权查询上追加条件，选项、统计和明细都受同一账号权限限制。可用参数见 `server/record_pages.py`。
- 普通列表按记录编号倒序。分组列表按组内最大记录编号倒序，`total` 统计组数，`items` 返回本页各组匹配的明细，可能多于每页组数。前端按同样的分组键展示，一家公司或一名意向用户的明细保持在同一页。

## 优先用通用能力

- 流程 ID 必须对应目录。平台标识需已在服务端字典中配置。参数支持 text、textarea、number、switch、select、multi 和 record。多选组合由业务入口逐组执行，参考招聘模块的 search.py。record 通过 source 指定上游流程 ID，执行时使用 job["inputs"]。
- 需要平台登录时设置 requires_login 为 true，在 job["channel"] 读取 port、protocol。平台身份识别放到 client/identities，复用 core.browser 的 CDP 或 BiDi。只操作已授权的页面，碰到验证、登录或重复跳转就停止。禁止在日志中输出完整 job、个人资料和访问令牌。
- 正常返回可序列化的对象列表，单次最多 500 条，总计不超过 1 MiB。通用结果表为 boss_job_summary，含 run_id、account_id、created 和 data。没有自定义 Vue 页面时自动生成表格。

## 长时运行与停止

智能客服这类需要一直运行、直到有人停止的流程，在 `app.json` 中设置 `"long_running": true`。

- 这类流程不受 `timeout` 限制，靠心跳保持有效。客户端约每 12 秒发送一次心跳，超过 120 秒没有心跳，记录转为“待核验”。
- 长时运行流程与普通任务分开执行，不占用设备上唯一的普通执行位，同一设备上可以同时跑同步、上架。每台设备最多同时运行 5 个长时运行流程。同一账号的同一流程同时只运行一个。
- 执行明细中正在执行的记录可以点“停止”，状态变为“停止中”。设备在下一次心跳时收到指令，在流程的当前目录创建 `STOP` 文件。
  - 长时运行流程有 60 秒收尾时间，用来保存已完成的部分并正常返回。返回的记录照常入库，运行状态为“已关闭”，结果显示“已手动停止 · …”。
  - 普通流程不检查停止信号，10 秒后会被强制结束，已经提交到平台的内容不会撤回。
- 用 `core.live` 读写这些状态：
  - `wait(秒数)`：代替 `time.sleep`，收到停止请求时提前返回 True。
  - `stopping()`：检查是否收到停止请求。
  - `report(online, message)`：上报实时状态。`online=False` 表示账号需要人工处理，例如重新登录或滑块验证。状态显示在执行明细和账号管理的“登录状态”列，`message` 最多 200 字。
- 长时运行流程使用账号浏览器期间，客户端暂停对该浏览器的空闲登录检测。账号是否在线由流程自己用 `report` 上报。

```python
from core.live import report, wait

def execute(job):
    handled = 0
    report(True, "在线 · 等待消息")
    while not wait(3):
        handled += poll_once(job)  # 只做一小步，便于及时停止
        report(True, f"在线 · 已处理 {handled} 条")
    return [{"已处理": handled}]
```

## 为多选参数增加层级

在流程自己的 `frontend/filters.json` 中按参数名声明分组。一级分组的值可直接是选项数组，也可以再按子类划分。

```json
{
  "city": { "浙江": ["杭州", "宁波"] },
  "position": { "互联网/AI": { "后端开发": ["Java", "Python"] } }
}
```

仅匹配的 `multi` 字段显示树形选择器，其余字段保留原控件。传给执行器的仍是叶子名称数组，不包含父节点。修改分组后重新构建界面并发布。完整示例见 [BOSS 筛选分组](../apps/boss/recruitment/frontend/filters.json)。

## 需要独立业务表时

服务端启动时按流程 ID 查找受信任的 Python 适配器。示例见 `server/workflows/boss/recruitment.py`。定义 KEY 为完整流程 ID，提供三个入口。

1. `initialize(db)` 创建独立表，检查字段并设置 db.outputs[KEY]。结果表应提供通用结果列，专用表使用平台前缀。已有表需要单独评估和执行迁移。
   模块导出默认只包含主业务表。多表模块可实现 `export_related(device, primary)`，返回关联表到授权查询的映射。按账号隔离的表使用 `authorized_rows`，共享表通过已授权的主表查询关联，参考招聘和拓客模块。无需注册新的下载接口。

2. `register(app, db)` 只注册本流程独占的接口。如需执行中回传，清单声明独立的 callback 名，接口为 `/api/<callback>/{ident}/{action}`。核对设备、流程、运行编号、有效期和运行凭据，参考招聘流程。没有回调时此函数可以留空。
3. `finish(conn, job, result)` 在结束事务中处理落库、释放预留并返回简短结果。使用专用适配器后需要自行处理成功和失败时的落库逻辑。

## 行业归类

安装模板后，管理员可在「数据字典」中编辑行业并勾选新模板。每个行业对应 `industry` 类字典项，值为逗号分隔的流程 ID，最长 1024 个字符。新部署的默认分类由 `server/industries.py` 初始化，重启只补缺失项，保留管理员调整。行业关系不修改模块版本或任务绑定。

## 定制任务表单

平台通用表单由 shared/ui/TaskForm.vue 根据清单生成。需要联动字段时，在应用下提供 frontend/TaskFields.vue，接收 state、accounts、form、flow，修改 form.accounts 和 form.params。任务名、执行计划、预设和保存逻辑由公共表单处理。服务端适配器可提供 validate_task(params, selected) 检查账号与参数联动，在创建、升级和派发时执行。参考 apps/social/prospects 和 server/workflows/social。定制记录页依然使用 frontend/Records.vue。

## 测试与发布

```powershell
python -m tools.modules check
python -m unittest discover
python -m tools.modules pack boss.job_summary
npm.cmd run build
python -m tools.release
```

普通流程升级只需递增版本，在服务端和对应桌面端运行 `python -m tools.modules install 包路径`，然后重启并在任务管理确认新版。运行摘要由清单和 worker 文件生成。新增或修改 Vue 页面需重新构建服务端静态文件，自定义服务端适配器需随服务端单独发布。这两部分不会通过安装 .hlapp 自动激活。不要把测试代码放进 worker 目录。

桌面执行器在独立进程中执行流程代码，能隔离一般异常，无法隔离恶意代码。只安装经审查的包。
