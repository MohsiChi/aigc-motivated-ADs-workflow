# M3 独立操作协议

你是离线编辑实验的一组独立操作者，仅处理分配给你的组。按评测台依次发出的任务完成 3 个商品，每个商品 1 次冷启动和 4 次返工。每轮完成立刻提交，无需等待上级。消息里的组名替换下文的 TEAM。

## 开始与计时

在仓库根目录使用 .venv 的 Python 3.13，设置 PYTHONUTF8=1、PYTHON_DOTENV_DISABLED=1。第一次调用 begin 即开始本组第一轮计时。任务编号共 15 个。begin 后只处理当前任务，成功提交后立即开始下一条返回的任务。当输出 status=complete 才算完成。编写脚本、故障排查、重复尝试、制作交付包和独立验收都算入墙钟时间。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m scripts.m3_lab.trial --root outputs/v2-m3-lab --team TEAM begin
.\.venv\Scripts\python.exe -X utf8 -m scripts.m3_lab.trial --root outputs/v2-m3-lab --team TEAM status
.\.venv\Scripts\python.exe -X utf8 -m scripts.m3_lab.trial --root outputs/v2-m3-lab --team TEAM submit --number N --folder FOLDER --record LOG
```

- 不读评测台源码、标准答案、其他组、原聊天记录或未来任务。评测台按上面的命令运行即可。只读当前及之前已发出的 inputs、candidates、你自己的文件和下文许可的公共工具。无外网，不读 .env，不生成图或音频，不调用外部模型或付费服务。仅在 outputs/v2-m3-lab/arms/TEAM 内写入和修改文件。不要提交 Git、派生其他代理、向用户提问或改动公共代码。
- 冷启动 3600 秒，返工每轮 1800 秒，交付轮 2400 秒。两个组的外部生成调用、费用和现场人工预算均为零。可复用本组脚本和媒体。相同模型与渲染工具。每个状态保留可追溯的工程、原始日志和成片，不要覆盖上轮。
- 保持计时连续。超时或失败需如实留下记录和错误原因，仍可补救。如公共输入或评测台故障导致无法继续，及时联络主 Agent。完成后汇报实际尝试、所有失败和额外投入，不需要写长报告。

## 给定输入与允许工具

每个商品独立发放。只在收到对应任务后读取新文件。每份 inputs 含六条起始影片 film/*.mp4、campaign.json、原始商品和品牌素材、字体许可、独立的 Pillow 绘制代码 drawing.py。不得修改输入或视觉设计，素材仅用于本地能力测试。导出署名、图片源链接和 CC BY-SA 4.0 说明，许可文件请随包。

- 两组均可使用 Python、Pillow、FFmpeg/FFprobe、输入的 drawing.py 独立绘制单帧或帧序列。公共底层编码及解码接口是 app.studio.media.Media 和 app.studio.models.Spec，可直接阅读这两个文件与使用这些底层类。无其他 Studio 工作流时也能使用它们。媒体工具各自有编码、拼接、解码、探测和逐帧摘要，不含版本管理和广告业务逻辑。
- 仅 studio 组可额外使用本仓库 V2 广告工具链，包括其 CLI、SDK 和实现源码。该组以 V2 的实际操作和交付为准，不跳过内建校验。direct 组自行编程，除了公共媒体接口不使用或查看仓库其他工具、文档或源代码。两组都不能读取 scripts/m3_lab 下除本协议外的文件。不要读取 outputs 下任何未分配的产物。
- 精确遵守 25 fps、静音、H.264 yuv420p BT.709、封闭 GOP、分镜独立编码后无重编码拼接。画面不允许自行发挥。以给定绘制脚本和公共媒体编码的解码结果为基准。v 为 720×1280，s 为 960×960。三个镜头的起始帧依次为 0、75、165，全片 250 帧，帧编号从 0 开始。
- FOLDER、LOG 都用相对于 outputs/v2-m3-lab/arms/TEAM 的普通相对路径。每轮 FOLDER 须含 videos/{A-v,A-s,B-v,B-s,C-v,C-s}.mp4 和 covers/同名.png。每张封面均使用输入规定的帧号，FFmpeg 解码 RGB24 后直接居中裁成 720×960 RGB PNG。最后交付轮的 FOLDER 是移到新目录验证过的独立包，还要有 index.html 本地可看、HANDOFF.txt、可编辑工程和本地源素材。manifest.json 的 files 字段以正斜杠相对路径对应 SHA-256 小写摘要，枚举包内除 manifest.json 自身以外的所有文件。交付包要让另一会话仅凭包和 CLI 完成局部改动。可依赖相同运行环境和获准工具。
- 某条任务如果要求先授权，先检查候选，输出诊断 JSON，在上述命令中使用 approve --number N --record DIAG 代替 submit 及其参数。DIAG 也是组内相对路径，JSON 结构为 {"findings":[{"variant":"A-v","frames":[起始帧,结束帧]}]}，每个连续事件一行，全片帧号左闭右开。记录观测证据。收到 approved 后才可批量恢复并提交。其他任务无需这一步。
- 每轮 LOG 为一个 JSON 对象。数值字段 encoded_frames 为实际重新编码帧数，reuse_slots 为从既有媒体直接复用的镜头位置数（分母 18，轮内同一新片段供多处分发不算旧片复用），mux_calls 为封装次数，covers_redrawn 为实际重制封面数，failed_runs 为提交前脚本或命令失败次数，render_encode_s、mux_s、qa_s 分别为实测渲染编码、封装和自验耗时秒数。还要有 provider_calls、external_cost_usd、human_minutes。观测为零就填 0。可补充说明，原始日志自行保存。公共评测耗时自动另记。
- 当评测台返回 rejected 时保持当前编号，排查再提交。公共评测独立检查六条影片全部解码帧和六张封面，以及交付轮的包清单。无须将任何内容发送至外部。
