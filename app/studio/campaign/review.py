"""Static, file:// review. Every playable asset sits next to the page."""
from __future__ import annotations

from html import escape
from pathlib import Path
from string import Template

from .drawing import VARIANTS

LABELS = {"A": "轮廓揭示", "B": "材质近景", "C": "工作台"}
OPS = {"create": "首版", "move_caption": "单版改字幕", "change_price": "批量换价",
       "protect_square_logo": "方形标识重排", "select_cover": "重选封面",
       "repair_effect": "共享光效复原", "restore": "恢复历史设计", "branch": "独立分支"}


def review(folder, doc, settings, revision, plan, verification):
    facts = doc.facts
    price = facts.price(settings.price_id)
    name = escape(f"{facts.product} {facts.model}")
    covers = verification["covers"]
    cards = []
    for variant in VARIANTS:
        letter, shape = variant.split("-")
        ratio = "9:16" if shape == "v" else "1:1"
        cover = covers[variant]
        frame = cover["frame"]
        safe = " · ".join(plan["changed"].get(variant, [])) or "整片复用"
        cards.append(f"""<article data-shape="{shape}">
  <header><b>{letter}</b><h2>{LABELS[letter]}</h2><span>{ratio}</span></header>
  <div class="screen"><video aria-label="{letter} {ratio} 成片" playsinline controls preload="none"
        src="videos/{variant}.mp4" poster="covers/{variant}.png"></video>
    <a class="still" href="covers/{variant}.png"><img src="covers/{variant}.png" alt="{variant} 封面"></a></div>
  <div class="actions"><a href="videos/{variant}.mp4">打开 MP4 ↗</a>
    <a href="covers/{variant}.png" download>封面 PNG ↓</a></div>
  <footer><span>{safe}</span><button class="seek" data-frame="{frame}">查看第 {frame} 帧</button></footer>
</article>""")
    detail = ""
    if verification.get("diagnosed"):
        content = []
        for finding in verification["diagnosed"]:
            start, end = finding["frames"]
            file = escape(finding["evidence"])
            content.append(f'<figure><img alt="批准版与故障候选标识对照" src="evidence/{file}">'
                           f'<figcaption>{escape(finding["variant"])} · [{start}, {end})'
                           f' · 峰值帧 {finding["worst_frame"]}</figcaption></figure>')
        detail = ('<details><summary>展开标识对照，左为批准版，右为隔离候选</summary>'
                  '<div class="cases">'+"".join(content)+'</div></details>')
    counts = verification["counts"]
    html = Template(Path(__file__).with_name("review.html").read_text("utf8"))
    output = html.substitute(name=name, sku=escape(facts.capacity), revision=revision,
                             operation=OPS[plan["operation"]], price=price.amount, date=price.effective,
                             total=doc.total, seconds=f"{doc.total/25:g}",
                             protected=counts["protected_frames"], encoded=counts["encoded_frames"],
                             cards="".join(cards), detail=detail, brand=escape(doc.brand.id.upper()))
    (folder/"index.html").write_text(output, encoding="utf8")


def credits(doc):
    lines = ["本地工作流测试，历史美元定价，仅供比较。测试标识不代表厂商或经销商。",
             "商品规格来源", doc.facts.source]
    for p in doc.facts.prices:
        lines.extend([f"{p.id} · {p.effective} · USD {p.amount} · approved={p.approved}", p.source])
    for asset in doc.assets.values():
        lines.extend(["", f"{asset.kind} · {asset.credit}", asset.source, asset.license])
    lines.extend(["", "原始照片保持原文件。视频在照片上应用轮廓裁切、等比运镜、光效合成和文字叠加，封面裁自解码帧。",
                  "标识和商标权归各自权利人。"])
    license = doc.assets[doc.facts.photo].license
    if license == "https://creativecommons.org/licenses/by-sa/4.0/":
        lines.extend(["本示例照片及由其派生的成片、封面采用原图所列 CC BY-SA 4.0。", license])
    return "\n".join(lines)+"\n"
