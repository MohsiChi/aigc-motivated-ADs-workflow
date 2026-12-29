# Agent Video Studio · 可编程广告视频工作流

**V2.1-M3** 将一份获准商品资料编成三种开场、两种比例的六条广告，各自带一张来自成片的 3:4 封面。支持单版字幕覆盖、共享价签变更、候选光效隔离与批量复原、方形标识避让、回退及独立移交。保留 V1 服务、M1 示例和 M2 可编辑时间轴。

## V2.1-M3 快速体验

本次实测包在本地 `outputs/v2-m3-release/`，打开 `index.html` 即可播放。这里的商品原图和历史美元价格只用于本地评测。交付包与测试原图不随 Git 提交。复核时从仓库根目录执行以下 PowerShell 命令。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 -m app.studio doctor
& $py -X utf8 -m app.studio campaign --help
& $py -X utf8 -m app.studio campaign verify-export --source outputs/v2-m3-release/campaigns/board
```

从新素材开始可用 `python -m app.studio campaign schema` 查看清单契约，先用 `campaign create --manifest <清单路径> --dry-run` 做离线预检。复跑四轮返工、Python SDK 和接手示例见 [M3 开发与验收](docs/09-V2.1-M3开发与验收.md)，对照组与评测数据见 [M3 对照实验](docs/10-V2.1-M3对照实验.md)。

### 本次实测

- 在三个商品上，两组独立 Agent 各完成 3 次建项和 12 次返工。每组 18 条终版、18 张封面通过核验，授权外差异均为 0/15,435 帧。新会话接手各通过 3/3。独立 Agent 盲评 18 对均平票，未做真人审核或投放。
- 直接脚本组的返工中位耗时为 64.73 秒，V2 为 123.09 秒。**本次 V2 慢 90.1%，未达到节省 30% 的目标。** 两组均重编 1,035 帧。V2 花在工程创建、检查和交付复验上的时间较多。
- 留出集 63 个缺陷中，规则与几何命中 18 个，加入像素后 45 个，再加 OCR 后 54 个。无印刷参考的 9 个缺陷列为未判定。正式样片的 1,530 个带价帧和 6 张带价封面全部读数符合历史价格版本。
- `outputs/PINLAB-M3-6.zip` 可单独解压播放和移交主商品。完整版 `outputs/PINLAB-M3-full.zip` 含三款商品、匿名原片对照、实测数据和复跑资料。两份包都从内部的 `index.html` 开始。原始资料与使用范围见 `sources/NOTICE.txt` 和各商品的 `credits.txt`。

## 已有工作流

**V2.0-M2** 让 Agent 从 V1 任务或本地素材清单接手工程。在真实 MP4 上叠加 PNG 和字幕，预览接镜，区分单镜覆盖和共享修改，按计划局部重编码。每次发布都带有两版画面对照、逐帧证据、审片记录入口和可恢复的历史。**V1** 的任务服务与 `00~06` 导出、**M1** 的保温杯示例和已有工程均可继续使用。

## V2.0-M2 快速体验

一次运行制作两条原创新片和各自的改稿版。第一条把西柚气泡水的第二镜字幕向上移，同时复查前后两个接镜。第二条让两处共用摆动效果的几何图形一起减小振幅，保留锁定片尾。

从仓库根目录运行以下 PowerShell 命令。使用 Python 3.10+，准备好依赖和支持 libx264、libx264rgb、H.264 解码与 framehash 的 FFmpeg、FFprobe。中文示例需要可显示中文的字体，可用 `STUDIO_FONT` 指定本机字体文件。两片均静音，制作和复验无需密钥。

```powershell
$py = ".\.venv\Scripts\python.exe"
# 新环境先运行 python -m venv .venv 和 & $py -m pip install -r requirements.txt
& $py -X utf8 -m app.studio doctor
if ($LASTEXITCODE -ne 0) { throw "请先修复 doctor 报告的缺项" }
$run = "outputs/m2-" + [guid]::NewGuid().ToString("N").Substring(0,8)
& $py -X utf8 scripts/accept_studio_m2.py --out $run
if ($LASTEXITCODE -ne 0) { throw "样片或验收未完成，请检查输出" }
Invoke-Item -LiteralPath "$run/index.html"
```

总览可直接播放修订版。打开“对照审片”可同步查看原版和修订版、跳到改动最多的一帧、循环观看接镜并导出意见。保留完整输出目录，工程位于 `$run/soli` 和 `$run/orbit`。检查已生成的工程不依赖源目录。

```powershell
& $py -m app.studio inspect --root "$run/soli"
& $py -m app.studio verify --root "$run/soli" --revision r0002
& $py -m app.studio propose-repair --root "$run/orbit" --frame 18 --layer rotor --amplitude 12 --scope local
& $py -X utf8 scripts/check_studio_m2.py --out $run
```

最后两条命令分别给出只读的单镜候选和直接解码两版视频的独立复核。导入自己的素材、计划授权、Python SDK、人审、恢复及实测结果见 [M2 开发与验收](docs/08-V2.0-M2开发与验收.md)。压平视频只能作为底片，原有图案和字幕无法独立移除。

## V2.0-M1 保温杯示例

> 把第二镜的容量字幕抬高，别压到杯标，其余镜头都已确认。

运行示例会离线绘制一条虚构的 RIVO 保温杯广告。原坐标 `y=960`，请求坐标 `560` 会遮住标识。允许吸附时，工具根据标识保护框和 24 px 净距选出最近的合法坐标 `654`。它只替换第二镜的 200 帧，再逐帧复验两版 375 帧成片。先看 [实测记录与 T01–T11 验收](docs/07-V2.0-M1开发与验收.md)。

**准备环境**　从仓库根目录运行，使用 Python 3.10+。已有虚拟环境可直接复用。新环境先执行 `python -m venv .venv` 和 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`。需要可在 PATH 中找到的 FFmpeg 与 FFprobe，支持 libx264、libx264rgb、H.264 解码和 framehash。也可以用 `STUDIO_FFMPEG`、`STUDIO_FFPROBE` 分别指定可执行文件。imageio-ffmpeg 只能作为 FFmpeg 的后备来源。V2 无需启动 Web 服务、准备密钥或加载 `.env`。

### 1. 新建工程，先看计划

```powershell
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$python = ".\.venv\Scripts\python.exe"
$root = "outputs/v2-cup-" + [guid]::NewGuid().ToString("N").Substring(0,8)
& $python -m app.studio doctor
if ($LASTEXITCODE -ne 0) { throw "请先修复 doctor 报告的缺项" }
& $python -m app.studio demo --root $root
if ($LASTEXITCODE -ne 0) { throw "原版构建失败" }
& $python -m app.studio inspect --root $root

# 预期退出码 3，严格请求被拒，工程不变
& $python -m app.studio plan --root $root --request requests/strict.json
if ($LASTEXITCODE -ne 3) { throw "严格模式未按预期阻断" }

$plan = & $python -m app.studio plan --root $root --request requests/raise-caption.json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $plan.status -ne "ready") { throw "计划未通过" }
$plan | ConvertTo-Json -Depth 12
```

### 2. 执行已审计划，复验并打开审片页

在同一个 PowerShell 会话中确认 `applied_y`、`affected_frames`、`editable_scope` 和 `compute_scope`，然后继续运行。

```powershell
& $python -m app.studio apply --root $root --request requests/raise-caption.json --expect-plan $plan.plan_id
if ($LASTEXITCODE -ne 0) { throw "未发布修订版" }
& $python -m app.studio verify --root $root --revision r0002
if ($LASTEXITCODE -ne 0) { throw "独立复验失败" }
Invoke-Item -LiteralPath "$root/revisions/r0002/review/index.html"
```

审片页引用同一工程的两版 MP4 和本地 PNG，可用支持 H.264 的浏览器打开。保留整个工程目录，单独复制 HTML 会丢失资源。可在新进程执行 `python -m app.studio verify --root <工程目录> --revision r0001` 重新检查原版。输出默认位于 Git 忽略的 `outputs/`。

### 3. 用 Python SDK 完成相同操作

```python
from pathlib import Path
from uuid import uuid4
from app.studio import MoveRequest, Studio

root = Path("outputs") / f"sdk-{uuid4().hex[:8]}"
Studio.doctor()
Studio.demo(root)
studio = Studio.open(root)
state = studio.inspect()
request: MoveRequest = studio.request("requests/raise-caption.json")
plan = studio.plan(request)
print(plan["findings"], plan["compute_scope"])
if plan["status"] == "ready":
    result = studio.apply(request, expect_plan=plan["plan_id"])
    print(studio.verify(result["revision"])["comparison"])
```

- **接口**　每次 CLI 调用只向标准输出写一个 UTF-8 JSON。退出码为 0 成功、2 输入或能力错误、3 约束或版本冲突、4 执行或校验失败。SDK 接受 `MoveRequest` 或同结构字典，失败抛出 `StudioError`，通过 `as_dict()` 读取原因。
- **继续改稿**　用 `inspect` 读取当前版本、图层原值和请求契约。新请求写入工程内的新文件，更新 `base_revision`、`expected_y` 和 `requested_y`。已成功的请求与原计划摘要一起重放会返回原收据，`invocation_counts` 表示本次实际工作量。计划摘要不能认证调用者身份。
- **边界**　M1 接受一项 `move_layer_y` 操作。上层 Agent 负责把反馈转成结构化参数。M1 使用自带示例建片，支持硬切、无音轨、静态不透明字幕和已标注的保护图案。颜色与字形模板检查无法替代通用 OCR、商品事实核查或审美判断。使用 V1 工程或压平视频请走上方 M2 导入流程。
- **测试**　见 [离线回归命令](docs/07-V2.0-M1开发与验收.md#离线回归)。真实媒体测试属于完整验收，只有运行单元测试无法证明成片合格。

## V1 · AIGC Agent Workflow

> 一条 Multi-Agent 短视频广告生产流水线：输入一句话主题，自动产出成片
> 任务状态机 · 任务调度 · 5 个 Sub-Agent · Tool Calling · 质检返工 · 规范化导出

V1 定位为**单进程、单 Worker 的个人工程原型**：默认可离线生成演示成片，真实图片可通过可选 Provider 接入；真实图生视频模型尚未接入。质量门禁检查规则与产物契约，不包含视觉质量评估。详见 [项目评估与优化记录](docs/project-review-20261018.md)。

## V1 项目背景

项目源于 2026 年 7 月团队制作的《黑如漆·薄如纸 —— AIGC 唤醒龙山蛋壳黑陶古老文化血脉》（[完整视频](https://www.bilibili.com/video/BV1Brtg6AEgS/)）。当时人工撰写文案与分镜，使用即梦生成镜头素材，逐镜验收和返工，再用剪映完成剪辑。

本项目将其中可重复的步骤用于商品广告原型：输入主题，五个执行组件依次完成分镜、提示词、素材生成、规则检查与剪辑。任务提交后立即返回编号，后台执行期间记录状态、产物和重试原因。重点验证局部返工、失败处理和产物交付；生成内容能否商用仍需人工验收。

```
POST /api/v1/tasks {"topic": "给这双鞋子做个广告"}
        ↓ 202 立即返回 task_id
[Script Agent]  编剧：主题 → 分镜脚本（钩子/卖点/转化）
        ↓
[Prompt Agent]  提示词：分镜 → 逐镜图生/视频提示词（中英双语）
        ↓
[Generation Agent]  生成：Tool Calling 驱动，先关键帧后图生视频
        ↓
[Review Agent]  质检：6 条规则门禁（含广告法极限词）+ 分级裁决：MAJOR 返工 / BLOCKER 拦截不予交付
        ↓
[Compose Agent]  剪辑：字幕叠加 + 推近运镜 + 淡入淡出转场 → final.mp4
```

## 人工经验提炼而来的工作流workflow.
| 《蛋壳黑陶》人工做法 | 沉淀为本项目里的设计 |
|---|---|
| 即梦"首尾帧"模式串联镜头转场，保证镜头衔接不跳变 | Tool Calling 契约：先出关键帧、图生视频工具必须接收上一镜关键帧路径（先关键帧后成片） |
| "生成 → 验收 → 返工"逐镜质量门禁，废弃素材全程留痕可追溯 | 镜头级状态机 + Review Agent 规则质检返工闭环（BLOCKER 级合规失败不予交付）；steps/events 三表全程留痕 |
| 旁白成文后按字数/语速逐段对轨，保证声画同步 | 分镜契约内嵌 narration 旁白与 duration_s 秒级规格；旁白由 Compose 自动叠加为字幕（**仅测试档**，见"已知限制"） |
| 剪映人工剪辑（节奏/转场/混音）| Compose Agent 自动化合成 + 规范化产物目录（00~06，JSON/MD 双形态，Exporter 统一落盘） |

## V1 测试档说明

| 环节 | 现状 | 说明 |
|---|---|---|
| 编剧 / 提示词（LLM） | （如DeepSeek，可换任意 OpenAI 兼容模型） | `MOCK_LLM=0` 时真实调用；`=1` 时用确定性假数据（测试用） |
| 关键帧图片 | 三档可选（见下） | 测试档=占位图；免费档=测试文生图；生产档=预留位置 |
| 视频片段 | 免费/测试档 = 本地 ffmpeg 合成（画面是"动的运镜"，内容不产生新动作）；**生产级"真动"需接图生视频模型** | `tools/providers/jimeng_provider.py` 是预留插座 |
| 剪辑合成 | （ffmpeg：字幕 + 运镜 + 转场） | 基础版：无 BGM、无真人配音、无节奏变化；字幕仅在测试档合成路径生效（见"已知限制"） |
| 状态机 / 调度 / 重试 / 持久化 / 留痕 |  | 双层状态机、SQLite 三表、质检返工循环 |

三档素材生成（环境变量 `GEN_PROVIDER`）：

| 档位 | 设置 | 是什么 | 用途 |
|---|---|---|---|
| 测试档（默认） | `GEN_PROVIDER=mock` | PIL 画的占位卡片，**不按提示词生成内容**，零成本离线 | 验证流水线机制、跑测试、对外演示骨架 |
| 免费真实档 | `GEN_PROVIDER=pollinations` | 免费无 Key 的真实文生图（Flux），按提示词出图 | 低成本出"真图"；境外服务偶发不稳定；失败时任务报错留痕，手动切回测试档即可 |
| 生产档（占位） | `GEN_PROVIDER=jimeng` | 即梦/Seedance、GPT Image、Gemini 等真实多模态生成 | 实现两个方法 + 填 Key 即可接入，上层零改动 |

## V1 安装与配置

前置：Python 3.10+

```powershell
# 1. 克隆仓库
git clone https://github.com/MohsiChi/aigc-motivated-ADs-workflow aigc-agent-workflow
cd aigc-agent-workflow

# 2. 建虚拟环境 + 装依赖
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 3. 配置环境变量（"注册"你的 Key）
copy .env.example .env
# 用记事本打开 .env：
#   - 只跑测试档：什么都不用填
#   - 要真实 LLM：填 DEEPSEEK_API_KEY=你的key，并把 MOCK_LLM 改成 0

# 4. 只跑 V1 测试（全测试档，零成本）
.\.venv\Scripts\python -m pytest --ignore=tests/studio

# 5. 启动服务
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## V1 日常使用

**提交任务**（另开一个终端）：

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/tasks" `
  -ContentType "application/json; charset=utf-8" `
  -Body ([System.Text.Encoding]::UTF8.GetBytes('{"topic": "给这双鞋子做个广告", "product_info": "轻便跑鞋，透气网面", "scene_count": 3}'))
# → 返回 { task_id, status=PENDING, created_at }
```

**查询进度/结果**：

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/tasks/<task_id>" | ConvertTo-Json -Depth 8
```

**产物在哪里**：每个任务一个规范化目录 `outputs/<task_id>/`：

```
00_task.json        任务元信息
01_script/          分镜脚本（storyboard.json + 分镜脚本.md）
02_prompts/         逐镜生成提示词（prompts.json + 提示词.md，含英文版）
03_keyframes/       每镜关键帧
04_clips/           每镜素材片段
05_review/          质检报告
06_final/           成片 final.mp4
```

**模式切换**：`$env:MOCK_LLM="0"; $env:GEN_PROVIDER="pollinations"` 后再启动服务即为"真实 LLM + 免费真图"；全默认则零成本。

## V1 系统是怎么工作的

- **提交即返回**：`POST /tasks` 落库（PENDING）入队后立即返回 `task_id`，HTTP 请求不阻塞——长耗时生成任务的标准做法。
- **后台调度**：Worker 线程从队列取任务，按流水线顺序执行（v1 进程内队列；队列是注入的边界，v2 可换 Redis 而不动引擎）。
- **双层状态机**：任务级 `PENDING→RUNNING→SUCCEEDED/FAILED`；镜头级 `PENDING→GENERATING→IN_REVIEW→ACCEPTED/REJECTED→(返工)`，另有 `BLOCKED` 终态承载"合规门禁未通过、不予交付"。非法流转直接抛异常。
- **Artifact 驱动**：Agent 之间不互相"聊天"，只传递上一步的结构化产物——不背全量对话历史，上下文不膨胀。
- **质检返工闭环（分级）**：裁决带 owner / severity 双轴。R1/R2/R5 提示词问题先定向重写失败镜头的提示词，再生成依赖素材；R3/R4 素材问题只重跑生成，保留已通过镜头。每轮复检均执行交付门禁，R6 BLOCKER 不自动修复、不降级、不出成片。普通质量问题重试耗尽后可降级告警；**素材仍缺失或复检否定已接受镜头时，任务失败并保留审计记录**。
- **对 LLM 输出的工程兜底**：LLM 输出是不可靠依赖——JSON 契约兜底修复、返工原因喂回、漏镜自动补做，都是真实事故换来的防线。
- **生成工具执行边界**：执行前验证工具、参数与本轮镜头范围；视频只使用本镜头成功生成的关键帧。同一轮中的重复成功调用复用结果，补做沿用缓存与英文提示词；新一轮质检返工重新生成。脚本数量必须符合请求，镜头 ID 必须是唯一正整数。
- **双轨留痕**：SQLite 存任务/步骤/事件（API 可查、可审计）；磁盘存规范化产物目录（人可读、可交付）。
- **交付与恢复**：交付包导出成功、产物索引与事件落库后才发布 `SUCCEEDED`。重启重新调度 `PENDING`，将中断的 `RUNNING` 标记失败并尝试导出审计包，不自动重复外部生成。正常关闭等待当前任务收尾，积压任务留在数据库中。
- **运行模式可见**：Provider 初始化失败时仍回退 Mock，日志和 `/healthz` 返回实际生效的 Provider。

## 项目结构

```
app/
├── main.py            # FastAPI 入口（应用工厂 + Worker 生命周期）
├── config.py          # 配置（环境变量/.env，含 MOCK 开关）
├── api/               # API 层：路由 + 请求/响应模型
├── core/              # 调度层：state_machine / task_store / workflow / models / exporter / output_layout
├── studio/           # V2 本地工程、增量渲染、复验与离线审片
├── agents/            # 执行层：script / prompt / generation / review / compose 五个 Sub-Agent
├── tools/             # 能力层：Tool 注册表 + 生成 Provider（mock/pollinations/jimeng 占位）+ PIL/ffmpeg 渲染
└── llm/               # 能力层：DeepSeek 客户端 + JSON 解析
tests/                 # pytest：状态机 / 流水线（含返工路径）/ API
docs/                  # PRD / 架构设计 / 业界调研 / 开发日志（dev-log.md）
scripts/               # run.ps1 / test.ps1 / smoke_real_llm.py / recompose_showcase.py
```

## 文档索引（想深入了解）

1. [01-PRD.md](docs/01-PRD.md)：范围、用户故事、验收标准
2. [02-架构设计.md](docs/02-架构设计.md)：分层架构、双层状态机、Agent 契约、9 条设计决策、v2 路线
3. [03-业界方案调研.md](docs/03-业界方案调研.md)：MoneyPrinterTurbo / ShortGPT / LangGraph 等借鉴
4. [dev-log.md](docs/dev-log.md)：开发日志——每次会话做了什么、踩了什么坑、证据在哪
5. [V2 转型方案](docs/05-V2转型方案.md) 与 [开发交接](docs/06-V2开发交接提示词.md)
6. [V2.0-M1 开发与验收](docs/07-V2.0-M1开发与验收.md)
7. [V2.0-M2 开发与验收](docs/08-V2.0-M2开发与验收.md)

## V1 FAQ

**为什么测试档的成片是"卡片"？** 测试档的目的是零成本验证流水线机制（状态机/调度/质检/剪辑都在真实工作），不是出内容。要看真实画面用免费档或生产档。

**pollinations 挂了怎么办？** 换回 `GEN_PROVIDER=mock`；或用 `scripts/recompose_showcase.py` 拿历史任务的真实关键帧重剪成片，零生成成本。

**API Key 安全吗？** 只存在于本地 `.env`（已 gitignore，从不提交）；仓库提供 `.env.example` 模板。代码一律 `os.getenv` 读取。

**想接即梦/GPT Image/Gemini？** 实现 `app/tools/providers/jimeng_provider.py` 里的两个方法（提交异步任务→轮询→下载产物），`.env` 设 `GEN_PROVIDER=jimeng`，其余零改动。

## V1 已知限制

- 剪辑为基础版：**无 BGM、无真人配音、无节奏变化**；转场仅淡入淡出；旁白以字幕呈现，且**字幕只在测试档生效**（见下条）。
- 免费档图片质量依赖英文提示词（中文提示词对 Flux 系模型不敏感，本项目已自动切换英文版）。
- **仅支持单进程、单 Worker 共用一个数据库**，不要用 `uvicorn --workers N` 共享该库；启动恢复没有跨进程租约。正常关闭会等待当前生成/渲染结束，可能需要较长时间。中断任务不会自动续跑；并发/持久消息队列/成本计量仍为后续议题。
- **V1 旁白字幕**　真实图档的 Provider 直接返回镜头 MP4 时，V1 Compose 直接拼接，不烧录旁白。可在 M2 中显式映射干净底片并新增可编辑字幕。
- **质检能力有限**：当前检查文本规则、素材路径是否存在与时长字段，不判断画面内容、商品一致性或实际媒体完整性。R6 是有限词表规则检查，不等于全面内容审核；R6 自动文案修复尚未实现。
- **无指标端点与成本计量**：成功率/返工/延迟的原料已在 steps 表但未聚合暴露；LLM token usage 未落库，因此当前无法给出真实单条成本（不做估算伪装）。
