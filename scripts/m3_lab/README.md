# 复现实验

这组脚本属于评测台。生产引擎不会导入它们。完整工作流的独立对照需要真实操作者，不允许将自动回放的耗时填作新会话成绩。工程自测用 [accept_studio_m3.py](../accept_studio_m3.py) 即可。

## 固定输入

先将 [pinlab.py](../../app/studio/examples/pinlab.py) 中 `SOURCES` 所列输入置于同一文件夹。交付的 `sources/` 可直接用。公用画面由 [drawing.py](../../app/studio/campaign/drawing.py) 和两组均可调用的 Pillow、FFmpeg 媒体原语产生，编辑操作者不获得私下生成的参考答案。六片起始画面和素材摘要相同，不要求二次渲染已有批准画面。第一轮准备时间、实验台预渲染成本、编辑组耗时分别记录。

```powershell
$py = ".\.venv\Scripts\python.exe"
$source = "outputs/v2-m3-release/sources"
$lab = "outputs/paired-" + [guid]::NewGuid().ToString("N").Substring(0,8)
& $py -X utf8 -m scripts.m3_lab.seed --sources $source --root $lab
& $py -X utf8 -m scripts.m3_lab.inject --root $lab
& $py -X utf8 -m scripts.m3_lab.register --root $lab
```

先记录实验分组顺序、计时范围、预算、验收脚本和输入摘要。启动独立操作者并将 [protocol.md](protocol.md) 中的 `outputs/v2-m3-lab` 替换为这次的 `$lab`。每组只从自己的 `begin` 入口取得任务，不能读取当前案例以外的输入、隐藏参考或其他组文件。直接脚本组和 V2 组各自通过 15 个任务后，使用 `python -m scripts.m3_lab.results --root $lab --out <新目录>` 生成比较记录。实际研究采用串行工作、每组一个全新上下文、三商品轮换顺序。文件隔离以会话约束和独立工作目录实现，没有操作系统级访问控制。

## 盲评与接手

`blind --root LAB --out OUT --key MAPPING` 使用 9 对正序、9 对逆序的随机分配。评分者只可看 OUT 目录。标注 X、Y 是否可接受以及偏好 X、Y 或 tie。映射文件保留在评分目录外。对每条影片采集 4 个帧位和封面，允许另看同目录 MP4。提交后用 `blind --key MAPPING --responses RATINGS` 解盲。每次调用的模块前缀均为 `python -m scripts.m3_lab.`。

`handoff --root LAB --base NEW` 创建只包含各组最终交付和接手要求的副本。给新的接手会话的任务是将 B 竖版第二镜字幕相对初始模板上移 26 像素，保留此前所有改动。将结果写到 NEW 下相应组的 `output/商品代号`。加 `--record SCORE.json` 再运行即可用重新制作的目标镜头和原包其余 1,410 帧做验证。封面文件的摘要也需要全部保留。

## 质检分层消融

追加四张未用于主片或复测广告的照片及字体。清单见 [cards.py](cards.py)，照片位于 Raspberry Pi 官方文档仓库的同一提交，另需 Barlow Condensed Bold 的 OFL 文件和字体。该工作只使用历史声明以外的模拟数字测试识别器，画面包含 TEST 提示。

1. 用 `make_challenge --sources SOURCE --root QA` 分别创建校准集与留出集。每个集合拆为干净底图、匿名待测片及元数据、私有真值。两段互为正负对照的影片样本使用同一张源图与同样的数字。
2. 在各组 `inputs` 上单独运行 `inspect_sample --source DIR --record predictions.json --ocr-model MODEL`。这个进程不传入故障标签或注入参数。去掉最后一个选项即可测规则和像素。所有检查层收到完全相同的解码帧，轮换计算顺序。公共解码耗时和模型首次装载耗时单列。
3. 最后运行 `score --truth DIR/truth.json --decisions predictions.json --output score.json`。按连续事件计数。漏报表示有缺陷却放行，证据不足另记未判定。召回率分母为真实正例总数，包含未判定的正例。无报警时精确率为空。
4. 对整套结果的真人评审和图像质量的外推需要另行组织。此实验无法估计点击率和购买率。

## 从实验记录生成离线报告

下面的示例使用本次目录布局。重新执行时请指定新的输出目录。已封存的实验日志只能用来重建其对应的报告。若重新开展实验，应重新登记并运行全套分组操作。

```powershell
$e = "outputs/v2-m3-work"
& $py -X utf8 -m scripts.m3_lab.publish --lab outputs/v2-m3-lab `
    --assets $e --qa "$e/qa01" --ratings "$e/ratings.json" --key "$e/mapping.json" `
    --blind-dir outputs/v2-m3-blind --handoff-log "$e/handoff.json" `
    --frozen "$e/frozen" --validated outputs/v2-m3-acceptance `
    --out ("outputs/report-" + [guid]::NewGuid().ToString("N"))
```

- `--frozen` 指向与事前登记中相对路径一致的程序快照。程序和输入自登记后未修改时可省略。汇总前复查每条提交的影片、封面、操作者记录与实验台时钟，再核对故障定位区间和盲评文件摘要。
- `--validated` 指向逐商品独立执行工程验收后的根目录。只有每个 MP4 和 PNG 的原始字节摘要都与计时版相同才允许选用新包。省略后始终用计时版。建项和返工耗时全部取自完成独立验收时的时钟记录。
- `verification_bench --root 工程目录 --out 测量文件.json` 是额外的组件测量。它在相同六条成片上交替执行单路和有限并行解码，先要求八次校验结果完全一致，再比较耗时。数据不计入独立 Agent 的交付时间。
- 本次画面和完整实验的许可及商品来源见 [M3 对照实验](../../docs/10-V2.1-M3对照实验.md)。交付包的 `evidence/programs/timed.zip` 保留计时版的登记文件与两组实际脚本。新版本的回归测试与原始实验分开保存。
