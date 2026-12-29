"""Quarantine third-party light-pass candidates. Do not install any effect code."""
from __future__ import annotations

import shutil
from contextlib import closing
from pathlib import Path

from PIL import Image, ImageDraw

from ..models import StudioError, digest, require
from ..project import check_file, local, read_json, sha, write_json
from ..timeline.render import read_frames
from .drawing import VARIANTS
from .pixels import REGISTRATION_LIMIT, mark_error, opaque_error, GLYPH_LIMIT
from .schema import spec


def intervals(hits):
    """Collapse consecutive display frames into one event per continuous run."""
    result = []
    for index in sorted(hits):
        if not result or result[-1][1] != index:
            result.append([index, index+1])
        else:
            result[-1][1] += 1
    return result


def _compare(media, file, art, previous, variant):
    doc, canvas = previous.doc, spec(variant)
    start, end = doc.starts[1:]
    media.probe(file, canvas, doc.total, starts=doc.starts)
    hashes = media.frame_hashes(file, doc.total)
    normal = previous.frames[variant]
    require(hashes[:start] == normal[:start] and hashes[end:] == normal[end:],
            "候选还修改了共享光效之外的镜头，需要单独审查", code="OUT_OF_SCOPE", variant=variant)
    if hashes == normal:
        return {}, {}
    scores, peaks = {}, {}
    options = previous.settings.options(variant, "detail")
    with closing(read_frames(media, file, canvas, start, end-start)) as stream:
        for i, frame in enumerate(stream, start=start):
            v = art.layout(variant, "detail", i-start, **options)
            for key, sprite in art.sprites(v).items():
                error = opaque_error(frame, sprite)
                require(error is not None and error < GLYPH_LIMIT,
                        "发现与商品标识无关的叠层变动，请单独审查", code="OUT_OF_SCOPE",
                        variant=variant, frame=i, layer=key)
            score = mark_error(art, v, frame)
            require(score is not None, "缺少足够的标识像素", code="INCONCLUSIVE")
            if score > REGISTRATION_LIMIT:
                if i-1 not in scores:
                    first = i
                scores[i] = score
                if first not in peaks or score > scores[peaks[first]]:
                    peaks[first] = i
    if not scores:
        raise StudioError("INCONCLUSIVE", "候选确有像素变化，但标识形变证据不足，须人工判定", variant=variant)
    return scores, peaks


def _evidence(media, previous, variant, index, rect, path):
    from .render import still

    damaged = still(media, path.parent/(variant+".mp4"), variant, index)
    original = still(media, previous.video(variant), variant, index)
    l, t, r, b = rect
    region = l-12, t-12, r+12, b+12
    pair = Image.new("RGB", ((r-l+24)*12+8, (b-t+24)*6), "#10191A")
    for offset, frame in enumerate([original, damaged]):
        card = frame.crop(region).resize(((r-l+24)*6, (b-t+24)*6), Image.Resampling.NEAREST)
        color = "#A7EB56" if offset == 0 else "#FF713F"
        ImageDraw.Draw(card).rectangle((72, 72, card.width-72, card.height-72), outline=color, width=3)
        pair.paste(card, ((card.width+8)*offset, 0))
    pair.save(path)


def diagnose(repo, media, previous, art, source, variant, frame):
    source = Path(source).resolve()
    if variant not in VARIANTS or previous.doc.locate(frame)[0] != "detail":
        raise StudioError("UNSUPPORTED_REPORT", "此检查需提供第二镜内的一处商品标识时码")
    with repo.build() as stage:
        result = _quarantine(repo, media, previous, art, source, variant, frame, stage)
        if stage.exists():
            # A duplicate diagnosis verified the already sealed case. Discard only
            # the copies this invocation just created, never the existing case.
            for name in [*result["files"], "case.json"]:
                local(stage, name).unlink()
            stage.rmdir()
        stage.parent.rmdir()
        return result


def _quarantine(repo, media, previous, art, source, variant, frame, folder):
    scores_by_branch, findings, files = {}, [], {}
    # The effect is shared by detail *implementations*, even when the actual
    # output keys differ because of format, copy or local overrides.
    for key in VARIANTS:
        name = key+".mp4"
        incoming = local(source, name)
        if not incoming.is_file() or incoming.stat().st_size > 100*1024*1024:
            raise StudioError("MISSING_CANDIDATE", "需提供各分支候选片才能确认影响范围", variant=key)
        shutil.copyfile(incoming, folder/name)
        files[name] = sha(folder/name)
        scores, peaks = _compare(media, folder/name, art, previous, key)
        if not scores:
            continue
        scores_by_branch[key] = scores
        for ordinal, (a, b) in enumerate(intervals(scores)):
            peak = peaks[a]
            evidence = key+(f"-{a}" if ordinal else "")+".png"
            v = art.layout(key, "detail", peak-previous.doc.starts[1],
                           **previous.settings.options(key, "detail"))
            _evidence(media, previous, key, peak, art.landmark(v), folder/evidence)
            files[evidence] = sha(folder/evidence)
            findings.append(dict(variant=key, shot="detail", layer="product_mark", owner="shared_light",
                                 frames=[a, b], worst_frame=peak, error=scores[peak],
                                 threshold=REGISTRATION_LIMIT, box=list(art.landmark(v)),
                                 status="quarantined", evidence=evidence))
    if frame not in scores_by_branch.get(variant, {}):
        raise StudioError("INCONCLUSIVE", "报告时码没有复现标识形变，不得自动修改", variant=variant, frame=frame)
    body = dict(schema_version=1, base_revision=previous.revision, base_receipt=previous.receipt_hash,
                report=dict(variant=variant, frame=frame), implementation="workbench/light",
                candidates_checked=list(VARIANTS), affected=sorted(scores_by_branch), findings=findings,
                files=files, authorization="required", remedy="restore approved closed-GOP segments")
    case_id = digest(body)
    body["case_id"] = case_id
    write_json(folder/"case.json", body)
    dest = repo.path("cases/"+case_id)
    if not dest.exists():
        dest.parent.mkdir(exist_ok=True)
        folder.rename(dest)
    return load_case(repo, previous, case_id)


def load_case(repo, previous, case_id):
    folder = repo.path("cases/"+case_id)
    case = read_json(repo.path("cases/"+case_id+"/case.json"))
    require(digest({k: v for k, v in case.items() if k != "case_id"}) == case_id == case.get("case_id")
            and case["base_receipt"] == previous.receipt_hash, "诊断来源、版本或证据已变", code="STALE_CASE")
    for name, checksum in case["files"].items():
        check_file(folder, name, checksum)
    return case
