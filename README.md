# Agent Video Studio

**让 Agent 接手一条已经做好的片子，按需改稿，逐帧验收。**

V2.1-M3 · 本地 CLI / Python SDK · [快速体验](#quickstart) · [转型方案](docs/05-V2转型方案.md) · [对照实验](docs/10-V2.1-M3对照实验.md)

最早写这个项目时，我们希望用户只说一句话，就能拿到一条广告。

> 给这双鞋子做个广告。

现在，我们更关心用户看完第一版后说的下一句话。

> 把第二个镜头的字幕往上移一点，别挡住商品 Logo。其他地方我都很满意，不要动。

怎么向用户证明，**其他地方真的没动**？

## 从一部黑陶短片，到五个 Agent

2026 年 7 月，我们做了一部关于龙山蛋壳黑陶的短片 [《黑如漆·薄如纸》](https://www.bilibili.com/video/BV1Brtg6AEgS/)。当时，团队手写文案、拆分镜，用即梦逐镜生成素材。一个镜头没过，就改提示词、重做、再看。等镜头都过了，再进剪映对齐旁白和画面。

我们把这段经历写进了 [V1](https://github.com/MohsiChi/aigc-motivated-ADs-workflow/blob/006c26739b7d59e975cde656be4426dd86c7d812/README.md)。为了方便反复测试，选了商品广告做样例，把五道工序交给五个 Agent。

[编剧](app/agents/script_agent.py) → [提示词](app/agents/prompt_agent.py) → [素材生成](app/agents/generation_agent.py) → [规则质检](app/agents/review_agent.py) → [剪辑](app/agents/compose_agent.py) → `final.mp4`

这套[工作流](app/core/workflow.py)已经能按镜头返工。比如第三镜的提示词漏了商品关键词，就只重写这一镜的提示词，再生成依赖它的素材。任务和镜头各有一套状态机，SQLite 记录每一步，磁盘保留从分镜到成片的交付物。成片和质检报告都导出成功，任务才会进入 `SUCCEEDED`。

## 基座模型进步以后，谁来设计工作流？

后来做 [《Bad Apple!! · 朱蝕》](https://www.bilibili.com/video/BV1rZ1ozfEx8/) 时，我们在 B 站的标题里用了“**一句话生成**”这几个字。

听起来很像 V1 最初的设想。真正出乎意料的是，这部片子用到的制作工具，有不少是 Agent 边做边写的。随着基座模型的编程和工具调用能力突飞猛进，一个通用 Agent 已经能读懂工程，按镜头需要写渲染程序、安排时间轴，再用 FFmpeg 分段出片。

在 V1 里，我们先设计好工作流，再让 Agent 执行。到了《朱蝕》，**设计工作流本身也成了 Agent 能做的事**。那这个仓库还值得继续写什么？

粗剪版给了我们答案。约 11 秒，苹果贴脸了，要调整手腕动作和苹果的轨迹。到 59 秒，刀身弯了。再往后看，镰刀和乐器也出现了形变。原本让衣摆随风动的效果，也作用在了本该保持刚性的道具上。

只修那把刀，后面的镰刀照样会弯。改了共享效果，前面已经确认过的镜头又得重看一遍。换个 Agent 来接手，它能读懂渲染代码，却很难从一个 MP4 猜出昨天审片时我们决定保留什么。

**V1 的核心是一次能跑完的任务。V2 的核心是一份换人、换会话也能继续改的工程。**

这就是我们把 V2 做成可编程视频工具链的原因。创作者决定哪些地方值得改，通用 Agent 选择做法。Studio 把素材来源、图层、共享依赖和审片记录保存在工程里，算出改动会波及哪里，再用成片验证结果。V1 的任务服务仍然可以生成初稿。

## 把“其他地方不要动”做成一次验收

回到开头那句改稿意见。我们用一支 15 秒的虚构品牌保温杯广告来试。下图是第二镜的同一时刻，位于全片第 175 帧（从 0 计数）。留意杯身上的山形标识。

| 原版 · y = 960 | 请求位置 · y = 560 | 修订版 · y = 654 |
| :---: | :---: | :---: |
| ![原版的 500 mL 字幕位于杯底](docs/images/cup-175-before.png) | ![预演请求位置时，字幕遮住了杯标](docs/images/cup-175-request.png) | ![修订版把字幕移至杯标下方，留出 24 像素](docs/images/cup-175-after.png) |

左右两张取自实际 MP4。中间是冲突预演，没有写入成片。字幕原本在 `y=960`。直接移到 `560` 会盖住杯标，严格模式拒绝执行。允许自动避让时，离目标最近又能留出 24 px 净距的位置是 `654`。

1. **改之前**，`inspect` 读取当前版本和可编辑参数。`plan` 确认只改第二镜容量字幕的纵坐标，影响第 75 至 274 帧。
2. **改的时候**，`apply` 核对计划，只重新合成并编码这 200 帧。首尾两镜沿用已通过的片段。
3. **改完以后**，`verify` 重新解码两版成片。首尾共 **175 帧逐帧一致**。第二镜在编码前逐像素比对，新旧字幕框之外 **0 个像素改变**。

在离线审片页里，可以同步播放两版、放大杯标、循环看两处切点。我们还[故意让字幕只消失一帧](tests/studio/test_regression.py)，检查系统能否定位到那一帧并阻止错误版本发布。

## 当一份改稿意见牵动六条广告

[M1](docs/07-V2.0-M1开发与验收.md) 解决了单镜改稿。[M2](docs/08-V2.0-M2开发与验收.md) 增加了可编辑时间轴，可以导入 V1 任务或本地素材清单。字幕和透明图案分层保存。调整动效时，可以只改当前镜头，也可以找到共用这个动效的所有镜头，再复查它们与前后镜头的衔接。

[M3](docs/09-V2.1-M3开发与验收.md) 又把我们带回了电商广告。一次改价要覆盖所有版本，一次挪字幕可能只涉及其中一条。这很适合检验系统能否算对修改范围。

以 Raspberry Pi 3 Model B+ 为例。三种开场各出竖版和方版，共六条 10 秒广告，每条都从成片中选一帧裁成 3:4 封面。我们连续提了四次修改意见。

| 反馈 | 主商品实际改动 | 重编码帧数 |
| --- | --- | ---: |
| A 竖版第二镜字幕再抬高 40 px | 只改这一镜，六张封面都保留 | 90 |
| 六版都换成另一条历史价格记录 | 竖版和方版各重做一个共享尾镜，更新两张带价封面 | 170 |
| A 竖版第 119 帧的光效有问题 | 查到六条候选片都受影响，经确认后取回上次通过的片段 | 0 |
| 方版的标识会被平台控件挡住 | 调整三条方版共用的尾镜，更新一张封面 | 85 |

商品图和[历史价格](docs/10-V2.1-M3对照实验.md)仅用于本地评测。当前模板针对小型电子产品，输出静音视频。只有压平的 MP4 时，可以叠加新图层。要移除已经压进画面的字幕或价签，仍需干净底片。

## 通用 Agent 直接写脚本，结果怎样？

我们让两个独立的 Agent 用同一批素材、起始片和底层渲染工具完成相同任务。两组都能编写脚本并跨轮复用，其中一组还可以调用 Studio。每组处理三款商品、十二次返工，按相同的参考画面验收。

| [实测项目](docs/10-V2.1-M3对照实验.md) | 直接写脚本 | 使用 Studio |
| --- | ---: | ---: |
| 从收到反馈到独立验收完成的中位耗时 | **64.73 秒** | **123.09 秒** |
| 返工累计重编码 | 1,035 帧 | 1,035 帧 |
| 授权范围外出现差异的帧数 | 0 / 15,435 | 0 / 15,435 |
| 终版通过验收 | 18 条视频、18 张封面 | 18 条视频、18 张封面 |
| 新 Agent 不看旧对话接手改稿 | 3 / 3 | 3 / 3 |

原本的目标是把返工时间缩短 30%。**这次实验里，Studio 组的返工中位耗时反而高了 90.1%。**直接写脚本的 Agent 同样做到了局部重编和跨会话交接。两组重编帧数相同，Studio 在反复校验和交付复验上花了更多时间。独立 Agent 抽帧盲评的 18 对全部平票，实验没有真人评分或投放数据。

另一项测试给出了更具体的方向。在 63 个已知缺陷里，规则和几何检查找出 18 个，加入实际像素比对后找到 45 个，再加本地 OCR 找到 54 个。剩下 9 个缺少印刷标识参考图，系统将它们标为未判定。

所以，下一步我们会先减少同一次改稿里的重复校验，保留能发现新问题的像素检查和交付复验，再按[同一实验协议](scripts/m3_lab/protocol.md)重测从反馈到验收的时间。

<a name="quickstart"></a>

## V2 快速体验

从仓库根目录打开 PowerShell。准备 Python 3.10+、FFmpeg 和 FFprobe，FFmpeg 需支持 H.264 解码、`libx264`、`libx264rgb` 和 `framehash`。找不到可执行文件时，可设置 `STUDIO_FFMPEG`、`STUDIO_FFPROBE`。装好依赖后，保温杯示例可离线运行，无需 API Key、商品原图或后台服务。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -X utf8 -m app.studio doctor
if ($LASTEXITCODE -ne 0) { throw "请先处理 doctor 报告的缺项" }
```

**先看计划。** 示例会在新目录生成原版。第一次严格请求预期返回 `PROTECTED_OVERLAP` 和退出码 3。第二次允许自动避让，检查 `applied_y` 是否为 654、`estimated_encoded_frames` 是否为 200。

```powershell
$root = "outputs/cup-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
& $py -X utf8 -m app.studio demo --root $root
if ($LASTEXITCODE -ne 0) { throw "原版生成失败" }

& $py -X utf8 -m app.studio plan --root $root --request requests/strict.json
if ($LASTEXITCODE -ne 3) { throw "预期杯标保护规则拒绝这次请求" }

$edit = "requests/raise-caption.json"
$plan = & $py -X utf8 -m app.studio plan --root $root --request $edit | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $plan.status -ne "ready") { throw "计划未通过" }
$plan | Select-Object old_y, requested_y, applied_y, affected_frames, estimated_encoded_frames
```

**再执行并复验。** 继续使用同一个 PowerShell 窗口。`--expect-plan` 把这次执行绑定到刚才查看的计划。最后一行打开本地审片页。

```powershell
$result = & $py -X utf8 -m app.studio apply --root $root --request $edit --expect-plan $plan.plan_id | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "改稿失败" }
$check = & $py -X utf8 -m app.studio verify --root $root --revision $result.revision | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $check.passed) { throw "复验失败" }
$check.comparison | Select-Object changed_frames, unchanged_frames, outside_changed_pixels
Invoke-Item -LiteralPath "$root/$($result.review)"
```

保留整个 `$root` 目录。原版和修订版分别在 `revisions/r0001/`、`revisions/r0002/`，每一版都有 `final.mp4`、执行记录和验证结果。

<details>
<summary>用 Python SDK 独立完成相同改稿</summary>

```python
from pathlib import Path
from uuid import uuid4
from app.studio import Studio

root = Path("outputs") / f"cup-{uuid4().hex[:8]}"
Studio.demo(root)
project = Studio.open(root)
edit = project.request("requests/raise-caption.json")
plan = project.plan(edit)
if plan["status"] == "ready" and plan["estimated_encoded_frames"] <= 200:
    result = project.apply(edit, expect_plan=plan["plan_id"])
    print(project.verify(result["revision"])["comparison"])
    print(root / result["review"])
```

上层 Agent 负责把自然语言意见转成结构化请求。CLI 每次向标准输出写一份 UTF-8 JSON，SDK 失败时抛出 `StudioError`。操作契约和失败恢复见 [M1 验收记录](docs/07-V2.0-M1开发与验收.md)。

</details>

<details>
<summary>从自己的素材开始，或制作六条广告变体</summary>

- **时间轴**　[导入 V1 任务或本地 MP4](docs/08-V2.0-M2开发与验收.md)。用 `scripts/accept_studio_m2.py` 可离线生成气泡水广告和几何动效短片。中文排版可用 `STUDIO_FONT` 指定字体文件。
- **广告变体**　[准备品牌与商品清单](docs/09-V2.1-M3开发与验收.md)，用 `campaign create --manifest <清单路径> --dry-run` 预检。商品原图、实验成片、封面和可选 OCR 模型不随仓库分发。完整实验所需资料见[来源与许可](docs/10-V2.1-M3对照实验.md)和[复跑说明](scripts/m3_lab/README.md)。

```powershell
& $py -X utf8 -m app.studio campaign --help
& $py -X utf8 -m app.studio campaign schema
```

</details>

<details>
<summary>启动 V1，跑最初的“一句话做广告”</summary>

单进程、单 Worker。默认演示用本地占位图和 FFmpeg 合成，测试分镜、返工、质检和导出。V1 支持可选文生图接口，真实图生视频接口仍为预留。配置见 [.env.example](.env.example)。

```powershell
$env:MOCK_LLM = "1"
$env:GEN_PROVIDER = "mock"
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个 PowerShell 窗口提交任务。可重复执行最后一行查询进度。

```powershell
$url = "http://127.0.0.1:8000/api/v1/tasks"
$body = @{ topic = "给这双鞋子做个广告"; scene_count = 3 } | ConvertTo-Json
$task = Invoke-RestMethod -Method Post -Uri $url -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))
Invoke-RestMethod -Uri "$url/$($task.task_id)" | ConvertTo-Json -Depth 8
```

返回 `SUCCEEDED` 后，从 `outputs/<task_id>/06_final/final.mp4` 查看成片。同目录的 `00_task.json` 和 `01_script/` 至 `05_review/` 记录分镜、提示词、关键帧、素材和质检结果。

</details>

## 测试与文档

[M3 验收记录](docs/09-V2.1-M3开发与验收.md)中的全仓测试共 **436 项通过**，包括 139 项 V1 回归。下列命令模拟外部生成服务，视频编码与逐帧解码使用本地 FFmpeg。

```powershell
$env:PYTHON_DOTENV_DISABLED = "1"
$env:MOCK_LLM = "1"
$env:GEN_PROVIDER = "mock"
& .\.venv\Scripts\python.exe -X utf8 -m pytest -o addopts= -q
```

- **项目沿革**　[最初的 PRD](docs/01-PRD.md) · [V1 架构设计](docs/02-架构设计.md) · [业界调研](docs/03-业界方案调研.md) · [架构图解](docs/04-架构图解.md) · [可靠性修复](docs/project-review-20261018.md) · [开发日志](docs/dev-log.md)
- **V2 设计与实现**　[转型方案](docs/05-V2转型方案.md) · [开发交接](docs/06-V2开发交接提示词.md) · [局部改稿](app/studio/) · [时间轴](app/studio/timeline/) · [多版广告](app/studio/campaign/)
- **验收与实验**　[M1 单镜修改](docs/07-V2.0-M1开发与验收.md) · [M2 跨镜复查](docs/08-V2.0-M2开发与验收.md) · [M3 六版交付](docs/09-V2.1-M3开发与验收.md) · [独立对照与盲评](docs/10-V2.1-M3对照实验.md)

[MIT License](LICENSE)
