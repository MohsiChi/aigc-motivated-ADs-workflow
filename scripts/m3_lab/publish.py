"""Assemble local evidence from accepted deliveries and independent logs, without re-rendering."""
from __future__ import annotations

import argparse
import shutil
from html import escape
from pathlib import Path

from PIL import Image

from app.studio.campaign.drawing import VARIANTS
from app.studio.campaign.render import still
from app.studio.campaign.schema import Manifest
from app.studio.examples.pinlab import CATALOG, DOCS, FONTS, LICENSE, SOURCES
from app.studio.media import Media
from app.studio.project import local, read_json, sha, write_json
from .blind import score as blind_score
from .cards import CHECKSUMS
from .results import save, summary
from .trace import preserve, reconcile
from .trial import GROUPS

HERE = Path(__file__).resolve().parent
NAMES = {"direct": "直接脚本", "studio": "V2 工具链"}
PHASES = {"cold": "建立工程", "local": "字幕", "price": "价格", "effect": "光效", "delivery": "交付"}
CATEGORIES = {"clearance": "平台遮挡", "copy": "禁用词", "ripple": "标识变形", "missing_logo": "标识缺失",
              "stale_price": "旧价残留", "retypeset_price": "不同字体价格", "unreferenced_print": "无原图标识"}


def sources(folder, assets):
    folder.mkdir(parents=True)
    notice = ["PINLAB · 本地能力评测资料，不涉及销售或代言。商品名与商标归各自权利人所有。",
              "照片由 Raspberry Pi Ltd 提供，来自其开放文档。原文件保持不变。",
              "样片、审片帧与封面采用轮廓裁切、刚性缩放、光效和文案合成，沿用 CC BY-SA 4.0。",
              "https://www.raspberrypi.com/licensing/", LICENSE, ""]
    for name, checksum in {**SOURCES, **CHECKSUMS}.items():
        if sha(assets/name) != checksum:
            raise ValueError(f"Source mismatch: {name}")
        shutil.copyfile(assets/name, folder/name)
        if name.endswith(".jpg"):
            source = DOCS.replace("/raspberry-pi/", "/sbcs/") if name == "rpi5.jpg" else DOCS
            notice.extend([name, source+name, checksum, ""])
    for item in CATALOG.values():
        notice.append("https://www.raspberrypi.com/"+item["facts"])
        for price, date, slug in item["prices"]:
            notice.extend([f"{date} · USD {price}", f"https://www.raspberrypi.com/news/{slug}/"])
        notice.append("")
    notice.extend(["PINLAB 为本地示例设计的测试标识。以下字体使用 SIL OFL 1.1，许可全文与字体同目录。",
                   FONTS+"spacegrotesk", FONTS+"notosanssc", FONTS+"barlowcondensed", "",
                   "评估视频额外的匿名测试素材同样来自开放文档。标注的数字为测试字符。"])
    (folder/"NOTICE.txt").write_text("\n".join(notice)+"\n", encoding="utf8")


def capture(lab, dest, report):
    media = Media.discover()
    dest.mkdir()
    rows = {r["stage"]: local((lab/"arms"/"studio").resolve(), r["folder"])
            for r in report["groups"]["studio"]["rows"] if r["product"] == "board"}

    def frame(stage, variant, number):
        root = lab/"injections"/"board" if stage == "fault" else rows[stage]/"videos"
        return still(media, root/(variant+".mp4"), variant, number)

    for v in VARIANTS:
        frame("delivery", v, 62).save(dest/(v+".jpg"), quality=93, subsampling=0)
    for slug, before, after, variant, at in [
        ("local", "cold", "local", "A-v", 116), ("price", "local", "price", "B-v", 218),
        ("effect", "fault", "effect", "A-v", 119), ("delivery", "effect", "delivery", "A-s", 224)
    ]:
        for tag, stage in [("before", before), ("after", after)]:
            im = frame(stage, variant, at)
            if slug == "effect":
                # Show precisely the same part of the product on both decoded frames.
                from app.studio.campaign.drawing import Artwork
                inputs = lab/"inputs"/"board"
                art = Artwork.from_folder(read_json(inputs/"campaign.json"), inputs)
                left, top, right, bottom = art.landmark(art.layout(variant, "detail", at-75))
                x, y = (left+right)//2, (top+bottom)//2
                im = im.crop((x-66, y-82, x+66, y+82)).resize((528, 656), Image.Resampling.NEAREST)
            im.save(dest/(slug+"-"+tag+".png"))


def _cards(out):
    records = read_json(out/"campaigns"/"board"/"project.json")["covers"]
    html = []
    for v in VARIANTS:
        f = records[v]["frame"]
        title = v[0]+"　"+("竖屏" if v[-1] == "v" else "方形")
        html.append(f'<article><button data-id="{v}" aria-label="播放{title}">'
                    f'<img alt="{title} 封面" src="campaigns/board/covers/{v}.png"></button>'
                    f'<h3>{title}</h3><span>源帧 {f:03d}　·　{records[v]["source_revision"]}</span>'
                    f'<div class="row"><a href="campaigns/board/videos/{v}.mp4">MP4 ↗</a>'
                    f'<a href="campaigns/board/covers/{v}.png">PNG ↗</a></div></article>')
    return "".join(html)


def delta(value):
    return f"{100*value:+.1f}%"


def _headline(report):
    delta_time = report["comparison"]["feedback"]["wall_median_saving"]
    if delta_time >= .3:
        return "本轮返工中位耗时达到 30% 节省目标。跨品类样本和真人审核仍待扩充。"
    if delta_time > 0:
        return "V2 缩短了本轮返工中位耗时，尚未达到 30% 的节省目标。"
    return "本轮直接脚本组返工更快。优先缩短建项与复验耗时，保留价格、权限和交付证据检查。"


def gallery(out, report, blind):
    treatment = report["groups"]["studio"]
    rows = []
    for name in GROUPS:
        g = report["groups"][name]
        f = g["feedback"]
        rows.append(f'<tr><td>{NAMES[name]}</td><td>{g["rows"][0]["elapsed_s"]:.1f} s</td>'
                    f'<td>{g["cold"]["median_s"]:.1f} s</td><td>{f["median_s"]:.1f} s</td>'
                    f'<td>{f["elapsed_s"]:.1f} s</td><td>{f["encoded_frames"]:,}</td>'
                    f'<td>{g["all"]["failed_runs"]}</td></tr>')
    contents = (HERE/"gallery.html").read_text("utf8")
    project = read_json(out/"campaigns"/"board"/"project.json")
    current = Manifest.model_validate(project["manifest"]).facts.price(project["settings"]["price_id"])
    year, month = current.effective.split("-")
    fields = dict(CARDS=_cards(out), EDITION=f"{year} 年 {int(month)} 月", AMOUNT=current.amount,
                  DELIVERED=treatment["stages"]["delivery"]["accepted"],
                  UNCHANGED=f'{treatment["feedback"]["outside"]} / {treatment["feedback"]["protected"]:,}',
                  MEDIAN=f'{treatment["feedback"]["median_s"]:.1f}',
                  DELTA=delta(-report["comparison"]["feedback"]["wall_median_saving"]),
                  RESULTS="".join(rows), FINDING=_headline(report),
                  BLIND=f'独立 Agent 在 {blind["pairs"]} 对匿名样片中给出 {blind["ties"]} 对平票。'
                        '这项测试没有真人评审或投放数据。')
    for tag, value in fields.items():
        contents = contents.replace("@@"+tag+"@@", str(value))
    assert "@@" not in contents
    (out/"index.html").write_text(contents, encoding="utf8")


def paired_costs(groups):
    """Display individual observations on one scale. Do not pool edits with cold starts."""
    a, b = [[row for row in groups[key]["rows"] if row["stage"] != "cold"] for key in GROUPS]
    longest = max(row["elapsed_s"] for row in a+b)
    products = {"board": "单板机", "keyboard": "键盘电脑", "slim": "窄板"}
    chart, faster = [], 0
    for x, y in zip(a, b, strict=True):
        if x["product"] != y["product"] or x["stage"] != y["stage"]:
            raise ValueError("Cannot pair different tasks")
        faster += int(y["elapsed_s"] < x["elapsed_s"])
        label = products[x["product"]]+" · "+PHASES[x["stage"]]
        bars = []
        for cost in (x, y):
            seconds = cost["elapsed_s"]
            bars.append(f'<div class="bar"><span class="{cost["team"]}" '
                        f'style="width:{100*seconds/longest:.2f}%" aria-label="{NAMES[cost["team"]]}">'
                        f'</span><b>{seconds:.1f} s</b></div>')
        chart.append(f'<div class="pair"><strong>{label}</strong><div>{"".join(bars)}</div></div>')
    return (f'<h3>逐次比较　·　V2 在 {len(a)} 次返工中有 {faster} 次更快</h3>'
            '<p>每项上方灰条为直接脚本，下方绿条为 V2。所有横条使用同一时间尺度。</p>'
            '<div class="chart">'+"".join(chart)+'</div>')


def results(out, report, blind, qa, handoff):
    def secs(v):
        return f"{v:.2f} s"

    def pct(v):
        return "—" if v is None else f"{v:.1%}"

    def table(headers, rows):
        return ('<div class="scroll"><table><thead><tr>'
                + "".join(f"<th>{escape(h)}</th>" for h in headers.split())
                + "</tr></thead><tbody>"
                + "".join("<tr>"+"".join(f"<td>{escape(str(x))}</td>" for x in row)+"</tr>" for row in rows)
                + "</tbody></table></div>")

    groups = report["groups"]
    rollup = []
    for stage, label in PHASES.items():
        a, b = [groups[k]["cold"] if stage == "cold" else groups[k]["stages"][stage] for k in GROUPS]
        rollup.append([label, secs(a["median_s"]), secs(b["median_s"]),
                       delta(b["median_s"]/a["median_s"]-1), a["encoded_frames"], b["encoded_frames"],
                       str(b["outside"])+" / "+str(b["protected"])])
    verdict = []
    for name in GROUPS:
        item = groups[name]
        totals, edits, fresh = item["all"], item["feedback"], item["cold"]
        verdict.append([NAMES[name], f'{fresh["first_pass"]}/18', f'{edits["first_pass"]}/72',
                        f'{edits["accepted"]}/72', totals["failed_runs"], totals["rejections"],
                        secs(edits["median_s"]), secs(edits["median_operator_s"]), edits["reuse_slots"],
                        edits["provider_calls"], edits["human_minutes"]])
    quality, by_category = [], []
    for level, label in (("rules", "规则＋几何"), ("pixels", "再加像素"), ("ocr", "再加 OCR")):
        row = qa[level]
        quality.append([label, row["tp"], row["added_tp"], row["fp"], row["fn"], row["unknown"],
                        pct(row["precision"]), pct(row["recall"]), pct(row["unknown_rate"]),
                        f'{row["measured_s"]:.3f}', f'{row["added_s"]:+.3f}', row["ocr_calls"]])
        for kind, values in row["by_category"].items():
            by_category.append([label, CATEGORIES[kind], values["n"], values["tp"], values["fp"],
                                values["fn"], values["tn"], values["unknown_fault"], values["unknown_clean"],
                                pct(values["precision"]), pct(values["recall"])])
    log = []
    for name in GROUPS:
        for r in groups[name]["rows"]:
            log.append([NAMES[name], r["number"], r["product"], PHASES[r["stage"]],
                        secs(r["elapsed_s"]), secs(r["desk_s"]), secs(r["render_encode_s"]),
                        secs(r["mux_s"]), secs(r["qa_s"]), r["encoded_frames"], r["covers_redrawn"],
                        r["reuse_slots"], r["failed_runs"], f'{r["accepted"]}/6',
                        f'{r["outside"]}/{r["protected"]}'])
    blind_data = blind["groups"]
    span = []
    for key, label in (("pilot", "探索 · 4 轮"), ("repeat", "复测 · 8 轮"), ("feedback", "全部 · 12 轮")):
        a, b = [groups[team][key] for team in GROUPS]
        comp = report["comparison"][key]
        span.append([label, secs(a["median_s"]), secs(b["median_s"]), delta(-comp["wall_median_saving"]),
                     secs(a["elapsed_s"]), secs(b["elapsed_s"]), delta(-comp["wall_total_saving"]),
                     secs(a["desk_s"]), secs(b["desk_s"])])
    engineering = ""
    if (out/"evidence"/"engineering").is_dir():
        engineering = ('<h2>05　单独复跑的工程验收</h2><p>以下记录来自修复后重新制作的工程。'
                       '三个商品的成片与封面均逐文件对照独立实验中保存的摘要，原始时间不变。</p>')
        for product, name in (("board", "单板机"), ("keyboard", "键盘电脑"), ("slim", "窄板")):
            files = (("scope", "期望范围"), ("case", "标识定位"), ("blocked", "拒绝部分授权"),
                     ("acceptance", "验收数据"), ("equivalence", "两次文件比对"))
            links = "　".join(f'<a href="engineering/{product}-{suffix}.json">{label}</a>'
                             for suffix, label in files)
            case = read_json(out/"evidence"/"engineering"/(product+"-case.json"))
            examples = []
            for issue in case["findings"]:
                src = "engineering/"+product+"/"+issue["evidence"]
                lo, hi = issue["frames"]
                title = f'{issue["variant"]}　[{lo}, {hi})　峰值帧 {issue["worst_frame"]}'
                examples.append(f'<figure><a href="{src}"><img loading="lazy" alt="{title}" src="{src}">'
                                f'</a><figcaption>{title}</figcaption></figure>')
            engineering += (f"<p>{name}　{links}</p><details><summary>查看{name}的六个标识对照</summary>"
                            '<p>左侧绿框为原来通过检查的画面，右侧橙框为被隔离的候选帧。'
                            '显示各自误差最大的时刻。点击图片可查看原尺寸。</p>'
                            f'<div class="cases">{"".join(examples)}</div></details>')
    preparation = read_json(out/"evidence"/"trace.json")["preparation"]
    prepare_time = sum(v["prepare_s"]+v["inject_s"] for v in preparation.values())
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PINLAB · 实测明细</title>
<style>
*{{box-sizing:border-box}}body{{margin:auto;max-width:1310px;padding:40px 4% 80px;background:#f6f6f0;color:#153332;
font:16px/1.7 system-ui,"Microsoft YaHei",sans-serif}}p{{max-width:960px;color:#415751}}
h1{{font-size:clamp(30px,5vw,58px);line-height:1.12;letter-spacing:-.04em}}h2{{margin:44px 0 14px}}
a{{color:#006847}}.scroll{{overflow:auto;margin:15px 0 28px}}table{{width:100%;white-space:nowrap;border-collapse:collapse;
font-size:14px;text-align:right;font-variant-numeric:tabular-nums}}td,th{{padding:10px 13px;border-bottom:1px solid #c2cec1}}
th{{background:#123e38;color:#f8ffe0}}tr:nth-child(even){{background:#edf1e6}}td:first-child,th:first-child{{text-align:left}}
section{{border-left:5px solid #387e51;background:#e0efcd;padding:18px 24px}}summary{{cursor:pointer}}
.chart{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,410px),1fr));gap:0 30px}}
.pair{{display:grid;grid-template-columns:7.4em 1fr;align-items:center;padding:10px 0;border-top:1px solid #c2cec1;font-size:14px}}
.bar{{display:flex;align-items:center;padding-right:5em;font-size:12px;font-variant-numeric:tabular-nums}}
.bar span{{height:9px;flex:none}}.bar b{{width:0;text-indent:6px;white-space:nowrap}}.direct{{background:#849597}}.studio{{background:#13704a}}
details{{margin:12px 0}}.cases{{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(285px,100%),1fr))}}
figure{{margin:0}}figure img{{width:100%;height:auto}}figcaption{{font-size:14px}}
</style><a href="../index.html">← 返回样片</a><h1>返工与质检实测</h1>
<section>{_headline(report)}</section>
<h2>01　耗时与正确交付</h2>
<p>3 个商品，各有 6 条片和 4 轮返工。两名独立 Agent 从同一渲染输入和相同起始片出发，按商品轮换任务顺序。每轮以系统发放任务为起点，以独立程序验收为终点。脚本编写和出错重试包含在内。两组顺序由启动前抽签确定。共同输入、答案和候选故障的制作合计 {prepare_time:.1f} 秒，单独记录。成本为本地运行的额外外部调用费用，不含硬件、电力与 Agent 订阅。</p>
{paired_costs(groups)}
{table("返工 脚本中位 V2中位 中位变化 脚本总计 V2总计 总计变化 脚本验收台 V2验收台",span)}
<p>耗时变化按 V2 除以直接脚本再减一计算，正数表示 V2 更慢。两组都能复用起始成片。直接组采用原有影片建项，V2 组重新生成独立片段。单独比较冷启动和返工可以看出两种选择的代价。</p>
{table("路径 冷启动首交 返工首交 返工通过 预提交失败 退回 墙钟中位 扣验收台中位 复用位置 外部调用 人工分钟", verdict)}
<p>每类中位数各取 3 轮，帧数为该类 3 个商品的实际合计。冷启动没有父版，因此授权外分母为零。</p>
{table("任务 脚本中位 V2中位 耗时变化 脚本重编帧 V2重编帧 V2授权外差异",rollup)}
<p>初次通过以首次提交的完整片与封面为单位。提交前失败来自操作者日志，独立验收退回另记。两组共用画面素材和绘制脚本，结论仅限这套制作任务。</p>
<h2>02　按事件比较质检</h2>
<p>校准和评测分开用图。每个样例连续 8 帧，整段只计一次事件。真实缺陷被判为通过记为漏报，证据不够单列为未判定。召回率的分母包含未判定的真实缺陷，精确率在无报警时留空。下列秒数记录同一批解码画面上的额外检查工作，公共解码及读取 {qa["common_decode_load_s"]:.3f} 秒，模型首次初始化 {qa["cold_s"]:.3f} 秒另列。全部本地运行，额外模型服务费为零。</p>
{table("检查层 命中 新增 误报 漏报 未判定 精确率 召回率 未判定率 检查秒数 增量秒数 OCR次数",quality)}
<details open><summary>按缺陷类型分组</summary>{table("检查层 问题类型 事件 命中 误报 漏报 真阴性 缺陷未定 正常未定 精确率 召回率",by_category)}</details>
<h2>03　盲评与接手</h2>
<p>独立 Agent 隐去文件来源后审看 {blind["pairs"]} 对成片，平票 {blind["ties"]} 对。直接脚本组认可 {blind_data["direct"]["approved"]} 条，V2 组认可 {blind_data["studio"]["approved"]} 条。双方采用同一视觉设计且按相同的解码参考验收。平票只能说明该工作流的输出一致性。真人审美和投放表现未测。</p>
<p><a href="review.html">查看全部匿名审片和逐项意见 ↗</a>　<a href="handoff.json">查看接手验证 ↗</a></p>
<p>{escape(handoff)}</p>
<h2>04　完整轮次</h2>
<p><a href="registration.json">事前登记</a>　<a href="trace.json">时钟与文件核对</a>　<a href="programs/index.json">计时版本摘要</a>　<a href="protocol.json">预登记授权范围</a></p>
<p>“验收台”包含标准答案核对。“自验”由各组记录。其余时间包括工具启动、读写、编程、分析、错误处理、沟通和打包。各栏不能相加来代替墙钟计时。</p>
{table("组 序号 商品 阶段 墙钟 验收台 渲染编码 封装 自验 重编帧 重制封面 旧片复用 预提交失败 通过 授权外差异",log)}
<p><a href="comparison.json">全部数据</a>　<a href="rounds.csv">逐轮 CSV</a>　<a href="blind.json">盲评计数</a>　<a href="heldout.json">质检结果</a>　<a href="direct.json">直接组记录</a>　<a href="studio.json">V2 组记录</a></p>
{engineering}</html>"""
    (out/"evidence"/"results.html").write_text(page, encoding="utf8")


def blind_gallery(folder, mapping, ratings, report, evidence):
    """Keep the actual anonymous sheets and notes. File origins are revealed on demand."""
    destination = evidence/"sheets"
    destination.mkdir()
    notes = read_json(ratings, external=True)["pairs"]
    submitted = {(row["team"], row["product"]): row["movies"] for group in report["groups"].values()
                 for row in group["rows"] if row["stage"] == "delivery"}
    cards = []
    for index, (pair, case) in enumerate(sorted(read_json(mapping)["mapping"].items()), 1):
        if pair != f"P{index:02d}":
            raise ValueError(f"Unexpected pair {pair}")
        ballot, origins, players = notes[pair], [], []
        if sorted(case["files"]) != ["X", "Y"]:
            raise ValueError("Incomplete pair")
        for side, field in sorted(case["files"].items()):
            movie = submitted[field["arm"], case["product"]][case["variant"]]
            if (field["film"] != movie["mp4_sha256"] or field["cover"] != movie["cover_sha256"]
                    or sha(folder/pair/(side+".mp4")) != field["film"]
                    or sha(folder/pair/(side+".png")) != field["cover"]):
                raise ValueError("Blind file no longer matches submission")
            origins.append(side+"　"+NAMES[field["arm"]])
            if field["arm"] == "direct":
                file = f"{pair}-{side}.mp4"
                shutil.copyfile(folder/pair/(side+".mp4"), destination/file)
                location = "sheets/"+file
            else:
                location = f'../campaigns/{case["product"]}/videos/{case["variant"]}.mp4'
            if sha(evidence/location) != field["film"]:
                raise ValueError("Playback reference differs from blind source")
            players.append(f'<figure><figcaption>{side}</figcaption>'
                           f'<video aria-label="{pair} {side}" preload="none" muted playsinline '
                           f'controls src="{location}"></video></figure>')
        shutil.copyfile(folder/pair/"view.jpg", destination/(pair+".jpg"))
        acceptance = "　·　".join(side+(" 认可" if ballot[side] else " 保留意见") for side in ("X", "Y"))
        choice = {"tie": "平票", "X": "偏好 X", "Y": "偏好 Y"}[ballot["choice"]]
        cards.append(f'<article id="{pair}"><h2>{pair}　{choice}　<small>{acceptance}</small></h2>'
                     f'<a href="sheets/{pair}.jpg"><img loading="lazy" src="sheets/{pair}.jpg" '
                     f'width="1504" height="798" alt="{pair} 两组的四个源帧和封面"></a>'
                     f'<details class="screening"><summary>并排看原片</summary>'
                     f'<div class="players">{"".join(players)}</div>'
                     f'<div class="controls"><button type="button">一起播放</button>'
                     f'<input type="range" min="0" max="249" value="0" step="1" aria-label="{pair} 选择帧">'
                     f'<output>000 / 249</output></div></details>'
                     f'<p>{escape(ballot["notes"])}</p><details><summary>展开来源</summary>'
                     f'{escape(case["product"])}　{escape(case["variant"])}　/　{"　·　".join(origins)}'
                     f'</details></article>')
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>匿名审片逐项意见</title>
<style>body{max-width:1240px;margin:auto;padding:48px 4%;background:#f6f6f0;color:#153332;
font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif}img{width:100%;height:auto;display:block}
a,summary{color:#006847;cursor:pointer}article{margin:40px 0}small{font-size:14px;color:#526350}
.screening{padding:14px 18px;background:#eaf1e5}.players,.controls{display:flex;align-items:center;gap:12px}
figure{margin:14px 0;flex:1;min-width:0}figcaption{font-size:18px;text-align:center;font-weight:700}
video{display:block;width:100%;height:min(58vh,650px);object-fit:contain;background:#101d20}
.controls button{border:0;background:#154b3e;color:white;padding:11px 15px;cursor:pointer;border-radius:6px}
.controls input{flex:1;min-width:30px;accent-color:#006847}.controls output{font-variant-numeric:tabular-nums}
@media(max-width:600px){video{height:38vh}.screening{padding:10px}.controls{gap:5px}}</style>
<a href="results.html">← 对照实验</a>　<a href="../index.html">播放样片</a>
<h1>匿名审片逐项意见</h1><p>每组的第一行是 X，第二行是 Y。依次为第 10、62、116、215 帧和封面。
点击图片查看原尺寸。评审时没有组别、耗时和结果信息。以下为独立 Agent 的判断，真人审核另行进行。</p>"""
    controls = """<script>
document.querySelectorAll('.screening').forEach(panel=>{
  const [x,y]=panel.querySelectorAll('video'), range=panel.querySelector('input');
  const button=panel.querySelector('button'), out=panel.querySelector('output');
  const show=i=>{range.value=i;out.value=String(i).padStart(3,'0')+' / 249'};
  function go(frame){
    for(const film of [x,y]){film.pause();film.currentTime=(frame+.25)/25}
    show(frame);button.textContent='一起播放';
  }
  panel.ontoggle=()=>{if(panel.open){go(Number(range.value))}else{x.pause();y.pause()}};
  range.oninput=()=>go(Number(range.value));
  button.onclick=()=>{
    if(!x.paused||!y.paused){go(Number(range.value));return}
    go(range.value==='249'?0:Number(range.value));
    button.textContent='一起暂停';
    Promise.all([x.play(),y.play()]).catch(()=>{button.textContent='一起播放'});
  };
  x.ontimeupdate=()=>{if(!x.paused)show(Math.min(249,Math.floor(x.currentTime*25)))};
  x.onended=()=>{show(249);button.textContent='一起播放'};
});
</script>"""
    (evidence/"review.html").write_text(page+"".join(cards)+controls+"</html>", encoding="utf8")


def copy_delivery(lab, row, out, validated=None):
    """Link the separately tested build to the timed submission, without merging times."""
    item = row["product"]
    timed = local(lab/"arms"/"studio", row["folder"])
    source = validated/item/"移机 复验" if validated else timed
    dest = out/"campaigns"/item
    if sorted(row["movies"]) != sorted(VARIANTS):
        raise ValueError("Missing timed variants")
    proofs = {}
    for v in VARIANTS:
        proofs[v] = {}
        for directory, ext, field in (("videos", "mp4", "mp4_sha256"), ("covers", "png", "cover_sha256")):
            name = f"{directory}/{v}.{ext}"
            expected = row["movies"][v][field]
            if sha(local(timed, name)) != expected or sha(local(source, name)) != expected:
                raise ValueError(f"{item}/{name} differs from the original timed submission")
            proofs[v][field] = expected
    shutil.copytree(source, dest)
    for name, sig in read_json(dest/"manifest.json")["files"].items():
        if sha(local(dest, name)) != sig:
            raise ValueError(name)
    if validated:
        evidence = out/"evidence"/"engineering"
        evidence.mkdir(exist_ok=True)
        for filename in ("acceptance", "blocked", "case", "scope"):
            shutil.copyfile(validated/item/(filename+".json"), evidence/f"{item}-{filename}.json")
        proof = dict(schema_version=1, same_movie_and_cover_bytes=True, product=item,
                     timed_manifest=sha(timed/"manifest.json"), delivery_manifest=sha(dest/"manifest.json"),
                     files=proofs, timed_submission=row["number"], time_replaced=False)
        write_json(evidence/(item+"-equivalence.json"), proof)


def package(lab, assets, qa, ratings, key, handoff_log, out, blind_dir, validated=None, frozen=None):
    out.mkdir(parents=True, exist_ok=False)
    evidence = out/"evidence"
    evidence.mkdir()
    report = summary(lab)
    reconcile(lab, report, evidence)
    preserve(lab, frozen or Path.cwd(), evidence)
    save(report, evidence)
    for team in GROUPS:
        shutil.copyfile(lab/"records"/team/"timing.json", evidence/(team+".json"))
        for row in report["groups"][team]["rows"]:
            source = local(lab/"arms"/team, row["raw_record"])
            dest = evidence/"operations"/team
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest/("{:02d}.json".format(row["number"])))
    for row in report["groups"]["studio"]["rows"]:
        if row["stage"] != "delivery":
            continue
        copy_delivery(lab, row, out, validated)
        if validated:
            item = row["product"]
            folder = evidence/"engineering"/item
            folder.mkdir()
            case = read_json(validated/item/"case.json")
            truth = read_json(lab/"truth"/item/"events.json")["events"]
            if {f["variant"]: f["frames"] for f in case["findings"]} != {
                    v: event["interval"] for v, event in truth.items()}:
                raise ValueError("Independent regression failed to locate the same time spans")
            for issue in case["findings"]:
                name = issue["evidence"]
                path = local(validated/item/"project", f'cases/{case["case_id"]}/{name}')
                if sha(path) != case["files"][name]:
                    raise ValueError("Damaged peak frame")
                shutil.copyfile(path, local(folder, name))
    for name in ("protocol.json", "registration.json"):
        shutil.copyfile(lab/name, evidence/name)
    sources(out/"sources", assets)
    shutil.copyfile(lab/"inputs"/"board"/"pinlab.png", out/"sources"/"pinlab.png")
    for group in ("calibration", "heldout"):
        shutil.copyfile(qa/group/"score.json", evidence/(group+".json"))
        shutil.copyfile(qa/group/"predictions.json", evidence/(group+"-decisions.json"))
        shutil.copyfile(qa/group/"truth"/"truth.json", evidence/(group+"-truth.json"))
    for item in CATALOG:
        shutil.copyfile(lab/"truth"/item/"events.json", evidence/(item+"-events.json"))
        shutil.copyfile(lab/"inputs"/item/"fingerprints.json", evidence/(item+"-inputs.json"))
    capture(lab, evidence/"stills", report)
    blind = blind_score(key, ratings)
    blind_gallery(blind_dir, key, ratings, report, evidence)
    write_json(evidence/"blind.json", blind)
    shutil.copyfile(key, evidence/"blind-key.json")
    shutil.copyfile(ratings, evidence/"blind-ratings.json")
    shutil.copyfile(handoff_log, evidence/"handoff.json")
    outcomes = read_json(handoff_log)["outcomes"]
    numbers = {k: sum(r["status"] == "pass" for r in outcomes[k].values()) for k in GROUPS}
    handoff = ("额外接手任务要求只将 B 竖版第二镜上移 26 像素。分别核对成片的 1,500 帧与 6 张封面。"
               f'直接脚本组通过 {numbers["direct"]}/3，V2 组通过 {numbers["studio"]}/3。')
    gallery(out, report, blind)
    results(out, report, blind, read_json(evidence/"heldout.json"), handoff)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for field in ("lab", "assets", "qa", "ratings", "key", "handoff-log", "blind-dir", "out"):
        cli.add_argument("--"+field, type=Path, required=True)
    cli.add_argument("--validated", type=Path,
                     help="Use a new engineering acceptance directory after requiring identical MP4 and PNG hashes")
    cli.add_argument("--frozen", type=Path, help="Snapshot of the pre-registered program and inputs")
    args = cli.parse_args()
    package(**{k: path.resolve() if path else None for k, path in vars(args).items()})
