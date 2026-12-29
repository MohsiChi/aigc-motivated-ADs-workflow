# AIGC Agent Workflow

> V1　输入一句话主题，5 个 Sub-Agent 协作生成一条短视频广告。<br>
> V2　Agent Video Studio（Python SDK / CLI）· 局部返工 · 逐帧质检 · 同一商品多版成片 · [运行示例](#quickstart)

## 项目背景

我在[第一次提交的 README](https://github.com/MohsiChi/aigc-motivated-ADs-workflow/blob/94b3af03c08e249b4b9ca9baa0fac23bb27cc50c/README.md) 里写的是“本项目是对一段 AIGC 制作流程的反思性创作”。现在得改成两段了。

2026 年 7 月，我们团队做了《黑如漆·薄如纸 —— AIGC 唤醒龙山蛋壳黑陶古老文化血脉》（[完整视频](https://www.bilibili.com/video/BV1Brtg6AEgS/)）。立项参考历史文物及文献，我们自己写文案、做分镜，用 TeX 排版。镜头素材用即梦图生视频，首尾帧衔接转场，逐段经“生成、验收、返工”后进剪映剪辑。

当时这套流程完全可以跑通。让我觉得颇费时间的，倒是人对于细节强迫症式的完美渴求。关键帧不满意，反复“抽奖”，好不容易抽到一张满意的，拿去图生视频，又得接着抽。文案亦然，反复打磨，过于诗意化了，反倒有可能把蛋壳黑陶高柄杯的有关信息写得不够准确。

相较于这类科普短片，做商品 AI 广告，我以为牺牲些许对细节的把控以求快速成片，完全可以接受。当时的原话是“对于商品广告而言，完整性、时效性与推流方为第一性之所要”。

于是把上述人工制作流程移植到商品广告上，拆给 5 个 Agent 去做。输入一句“给这双鞋子做个广告”，按我事先写好的 [workflow](app/core/workflow.py) 跑。

[编剧](app/agents/script_agent.py) → [提示词](app/agents/prompt_agent.py) → [素材生成](app/agents/generation_agent.py) → [规则质检](app/agents/review_agent.py) → [剪辑](app/agents/compose_agent.py) → `final.mp4`

这就是 V1。任务、镜头各有一套状态机，按镜头质检、返工，SQLite 留痕，分镜、提示词、关键帧、片段、质检报告及成片按 `00~06` 落盘。（默认测试档用占位图和 FFmpeg 运镜，真实图生视频模型尚未接入。）

## 后来又做了个 Bad Apple!!

[《Bad Apple!! · 朱蝕》](https://www.bilibili.com/video/BV1rZ1ozfEx8/) 发 B 站时，标题里我写了“一句话生成”。若把后面我让它返工的那些话也算上，远不止一句。

譬如初版 11 秒左右，灵梦闭眼，苹果往嘴边一贴，我看着就觉得不舒服。0:59 妖梦的刀弯了，1:10 小町的镰刀也弯了。原意是让衣摆飘一飘，结果刀身也跟着飘。至于封面，另画了一张，我反倒更喜欢片子里苹果刚抛起来的那一帧，还得就着这一帧再裁个 3:4 的竖版。

前文所谓“对于细节强迫症式的完美渴求”，我自己倒是一点没少。

做这部 MV 没用到我上面写的 5 个 Agent。基模的能力突飞猛进，调用图像工具、写渲染程序、编排时间轴、用 FFmpeg 分段出片，一个通用 Agent 就能做。原先我写一套 workflow 供 Agent 做视频用，现在我让它做个视频，它顺带把做这条视频所需的 workflow 也写了。

这也让我重新考虑了一下，我当初想省掉的究竟是哪部分时间。苹果离脸多远看着舒服，我乐意让它反复改。可我既已指出妖梦的刀弯了，凡是用了同一段形变代码的道具，理应一并查一遍。难道魔理沙的扫帚、咲夜的飞刀、小町的镰刀，还得我挨个报时间码，改完了再从头看到尾，看看有没有把我原先满意的地方也给改了？

所以 [V2](docs/05-V2转型方案.md) 改得比较彻底。我把编排 workflow 这件事交还给 Agent，自己做一套供它调用的视频制作工具。每一镜用了哪些素材，哪些镜头共用一段动效，上一版哪些地方我已经验收过，都记在工程里。哪怕另开个会话，Agent 也能接着改。受影响的镜头一并查，只渲染需要返工的部分，最后拿两版成片逐帧比对。

## 还是拿商品广告做测试

[M1](docs/07-V2.0-M1开发与验收.md) 先用程序画了个保温杯。假定这条广告我看过了，其他地方都满意，单把第二镜的 `500 mL` 往上挪一点，别挡住杯标。

| 原版 · y = 960 | 请求位置 · y = 560 | 修订版 · y = 654 |
| :---: | :---: | :---: |
| ![原版的 500 mL 字幕位于杯底](docs/images/cup-175-before.png) | ![预演请求位置时，字幕遮住了杯标](docs/images/cup-175-request.png) | ![修订版把字幕移至杯标下方，留出 24 像素](docs/images/cup-175-after.png) |

上图是第 175 帧（从 0 开始计）。左右两张取自改动前后的 MP4。中间那张按指定坐标预演，真这么放，杯标就没了。

杯标保护框的下沿在 `y=630`，又要求留 24 px 间距。字幕从 `960` 往上挪，离 `560` 最近的合法位置便是 `654`。全片 15 秒，25 fps，只重新合成、编码了第二镜的 200 帧。首尾两镜共 175 帧，解码后逐帧相同。第二镜另在编码前比过一遍，新旧字幕框以外改动的像素数为 0。

我还专门试了下，[只抹掉其中一帧的 `500 mL`](tests/studio/test_regression.py)，字幕卡的底色、位置、两边的刻度分毫不动。单看坐标自然是对的，实际解码检查时这一帧就报了 `GLYPH_MISSING`。

[M2](docs/08-V2.0-M2开发与验收.md) 能导入 V1 任务和本地 MP4，字幕、透明图案分层，动效参数可以单镜改也可以共用。已经压进 MP4 的字幕得另有干净底片才能换。

到 [V2.1-M3](docs/09-V2.1-M3开发与验收.md)，拿 Raspberry Pi 3 Model B+ 做了三种开头，各出一条竖版、一条方版，共六条 10 秒的广告。封面沿用做《朱蝕》时的办法，各自从成片里挑一帧裁成 3:4。

| 反馈 | 实际改动 | 重编码帧数 |
| --- | --- | ---: |
| A 竖版第二镜字幕再抬高 40 px | 只改这一镜，六张封面都保留 | 90 |
| 六版的价格和标价年月一起改 | 竖版和方版各重做一个共享尾镜，更新两张带价封面 | 170 |
| A 竖版第 119 帧的光效有问题 | 查到六条候选片都受影响，经确认后取回上次通过的片段 | 0 |
| 方版的标识会被平台控件挡住 | 调整三条方版共用的尾镜，更新一张封面 | 85 |

这里的商品原图及两次[历史定价](docs/10-V2.1-M3对照实验.md)仅用于本地测试，未作实际投放。当前模板只试了小型电子产品，静音。

## 对照实验

既然 Agent 连 workflow 都能现写，我直接把素材丢给它，让它写脚本改，跟用我这套东西改，能差多少？

我让两个独立的 Agent 各做一遍。同样的原图、起始片和底层渲染工具，三个商品，每个改四轮。一组自己写脚本，另一组可以用 Studio。自己写好的脚本，下一轮当然也可以接着用。

| [实测项目](docs/10-V2.1-M3对照实验.md) | 直接写脚本 | 使用 Studio |
| --- | ---: | ---: |
| 从收到反馈到独立验收完成的中位耗时 | **64.73 秒** | **123.09 秒** |
| 返工累计重编码 | 1,035 帧 | 1,035 帧 |
| 授权范围外出现差异的帧数 | 0 / 15,435 | 0 / 15,435 |
| 终版通过验收 | 18 条视频、18 张封面 | 18 条视频、18 张封面 |
| 新 Agent 不看旧对话接手改稿 | 3 / 3 | 3 / 3 |

我原先给 V2 定的指标是返工耗时减少 30%，实测反倒多花了 90.1%（按中位数算）。两组连重编的帧数都一样，局部重渲染能省的，Agent 自己写脚本也省了。倒是我这边，片子改完验一遍，导出、换个目录又验，费了不少时间。

质检另外测了一遍。63 个故意做错的样例和 63 个正常样例混在一起，只查文案及几何位置，能查出其中 18 个问题。加上像素比对，能查出 45 个。再用 OCR 读价签，能查出 54 个。余下 9 个缺印刷标识的参考原图，程序没法判定。

18 对成片另找了个 Agent 抽帧盲评，全部平票。两组本就照着同一套参考画面改，拿这个结果评价广告拍得好不好，没什么意义。下一步我想先把同一次修改里重复做的校验省掉，再按[原来的办法](scripts/m3_lab/protocol.md)测一次。

<a name="quickstart"></a>

## V2 快速体验

只想跑上面那个保温杯例子，装好依赖即可，不用填 Key，也不用启动 V1 服务。以下在仓库根目录用 PowerShell 执行。

Python 3.10+，FFmpeg / FFprobe（需支持 H.264 解码、`libx264`、`libx264rgb` 和 `framehash`）。若没加到 PATH，可分别用 `STUDIO_FFMPEG`、`STUDIO_FFPROBE` 指定路径。

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -X utf8 -m app.studio doctor
if ($LASTEXITCODE -ne 0) { throw "请先处理 doctor 报告的缺项" }
```

先出原片。同样是移到 `y=560`，`demo` 会在工程的 `requests/` 下生成两份请求。第一份 `strict.json` 就是拿来试遮挡的，报 `PROTECTED_OVERLAP`（退出码 3）才对。第二份允许自动避让，应算出 `applied_y=654`，重编 200 帧。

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

接着在同一窗口执行。`--expect-plan` 用的是上一步返回的计划 ID。最后一行打开审片页，可以同步播放修改前后两条片子，逐帧看，也可以循环播放接镜处。

```powershell
$result = & $py -X utf8 -m app.studio apply --root $root --request $edit --expect-plan $plan.plan_id | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "改稿失败" }
$check = & $py -X utf8 -m app.studio verify --root $root --revision $result.revision | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $check.passed) { throw "复验失败" }
$check.comparison | Select-Object changed_frames, unchanged_frames, outside_changed_pixels
Invoke-Item -LiteralPath "$root/$($result.review)"
```

两条 `final.mp4` 分别在 `$root/revisions/r0001/`、`$root/revisions/r0002/`。审片页引用的是相对路径，要拷走的话把整个 `$root` 一起拷走。

<details>
<summary>用 Python SDK 改同一行字幕</summary>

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

上面“往上挪一点”这句话仍得由调用方转成具体参数。CLI 输入请求文件，标准输出为 UTF-8 JSON。SDK 出错抛 `StudioError`。详见 [M1 开发与验收](docs/07-V2.0-M1开发与验收.md)。

</details>

<details>
<summary>导入自己的素材 / 一次出六版广告</summary>

- **时间轴**　[导入 V1 任务或本地 MP4](docs/08-V2.0-M2开发与验收.md)。用 `scripts/accept_studio_m2.py` 可离线生成气泡水广告和几何动效短片。中文排版可用 `STUDIO_FONT` 指定字体文件。
- **广告变体**　[准备品牌与商品清单](docs/09-V2.1-M3开发与验收.md)，用 `campaign create --manifest <清单路径> --dry-run` 预检。商品原图、实验成片、封面和可选 OCR 模型不随仓库分发。完整实验所需资料见[来源与许可](docs/10-V2.1-M3对照实验.md)和[复跑说明](scripts/m3_lab/README.md)。

```powershell
& $py -X utf8 -m app.studio campaign --help
& $py -X utf8 -m app.studio campaign schema
```

</details>

<details>
<summary>V1 日常使用（给这双鞋子做个广告）</summary>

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

## 测试

[V2.1-M3](docs/09-V2.1-M3开发与验收.md) 在我本机跑了 436 项，全部通过（V1 原有 139 项）。LLM 及外部生成服务用 Mock，视频用本地 FFmpeg 实际编解码。

```powershell
$env:PYTHON_DOTENV_DISABLED = "1"
$env:MOCK_LLM = "1"
$env:GEN_PROVIDER = "mock"
& .\.venv\Scripts\python.exe -X utf8 -m pytest -o addopts= -q
```

## 文档索引

- **V1**　[最初的 PRD](docs/01-PRD.md) · [V1 架构设计](docs/02-架构设计.md) · [业界调研](docs/03-业界方案调研.md) · [架构图解](docs/04-架构图解.md) · [可靠性修复](docs/project-review-20261018.md) · [开发日志](docs/dev-log.md)
- **V2 设计与实现**　[转型方案](docs/05-V2转型方案.md) · [开发交接](docs/06-V2开发交接提示词.md) · [局部改稿](app/studio/) · [时间轴](app/studio/timeline/) · [多版广告](app/studio/campaign/)
- **验收与实验**　[M1 单镜修改](docs/07-V2.0-M1开发与验收.md) · [M2 跨镜复查](docs/08-V2.0-M2开发与验收.md) · [M3 六版交付](docs/09-V2.1-M3开发与验收.md) · [独立对照与盲评](docs/10-V2.1-M3对照实验.md)

[MIT License](LICENSE)
