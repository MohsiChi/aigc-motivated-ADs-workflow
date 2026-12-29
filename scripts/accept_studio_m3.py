"""Repeat the engineering acceptance from licensed local source files.

This is scripted functional verification. Timings here never replace the two
independent operators' logs. No network, secret, API or previous project needed.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from time import perf_counter

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.studio import Campaign, StudioError
from app.studio.campaign.constraints import artwork
from app.studio.campaign.drawing import SHOTS, VARIANTS
from app.studio.campaign.repository import paths, segment
from app.studio.examples.pinlab import CATALOG, build
from app.studio.media import Media
from app.studio.project import sha, write_json
from scripts.m3_lab.inject import render
from scripts.m3_lab.seed import EXPECTED, ORDERS, spec


def candidate(folder, studio, item):
    """Untrusted render of a proposed light pass. No broken video enters HEAD."""
    snap = studio.repo.load()
    source = artwork(snap.doc, paths(studio.repo.root, snap.doc))
    media = Media.discover()
    folder.mkdir()
    cache = {}
    for v in VARIANTS:
        key = snap.refs[v]["detail"]
        if key not in cache:
            cache[key] = folder/(key+".mp4")
            frames = render(source, v, snap.settings.options(v, "detail"), item)
            media.encode(cache[key], frames, spec(v))
        clips = [cache[key] if shot == "detail" else
                 segment(studio.repo.root, snap.segments[snap.refs[v][shot]]) for shot in SHOTS]
        media.join(clips, folder/(v+".mp4"), spec(v))


def incoming(studio, item, phase, output):
    if phase == "local":
        return dict(operation="move_caption", variant="A-v", expected_offset=0,
                    offset=EXPECTED["local"]["offset"], max_encoded_frames=90)
    if phase == "price":
        return dict(operation="change_price", expected_price="launch", price="update", max_encoded_frames=170)
    if phase == "delivery":
        return dict(operation="protect_square_logo", exclusion=EXPECTED["delivery"]["exclusion"],
                    max_encoded_frames=85)
    candidate(output/"quarantine", studio, item)
    report = studio.diagnose(output/"quarantine", variant="A-v", frame=119)
    assert set(report["affected"]) == set(VARIANTS)
    write_json(output/"case.json", report)
    return dict(operation="repair_effect", approved_variants=report["affected"],
                case_id=report["case_id"], max_encoded_frames=0)


def exercise(sources, output, item, ocr=None):
    output.mkdir(parents=True, exist_ok=False)
    write_json(output/"scope.json", dict(schema_version=1, product=item, expected=EXPECTED, order=ORDERS[item]))
    manifest = build(sources, output/"inputs", item)
    root = output/"project"
    sdk = Campaign(root)
    preflight = Campaign.create(None, manifest, dry_run=True)
    assert preflight["status"] == "validated"
    start = perf_counter()
    created = Campaign.create(root, manifest)
    log = [dict(stage="cold", measured_s=perf_counter()-start, **created)]
    print(item, "cold", created["counts"], flush=True)
    for phase in ORDERS[item]:
        start = perf_counter()
        current = sdk.inspect()["head"]
        request = dict(schema_version=1, base_revision=current, **incoming(sdk, item, phase, output))
        if phase == "effect":
            try:
                sdk.plan(dict(request, approved_variants=["A-v"]))
            except StudioError as exc:
                assert exc.code == "APPROVAL_SCOPE"
                write_json(output/"blocked.json", exc.as_dict())
            else:
                raise AssertionError("Incomplete authorization accepted")
        assert sdk.inspect()["head"] == current
        write_json(root/(phase+".json"), request)
        plan = sdk.plan(request)
        before = sdk.repo.load()
        result = sdk.apply(request, expect_plan=plan["plan_id"])
        elapsed = perf_counter()-start
        after = sdk.repo.load()
        assert sdk.apply(request, expect_plan=plan["plan_id"])["replayed"]
        assert result["counts"]["encoded_frames"] == request["max_encoded_frames"]
        assert set(plan["covers"]) == set(EXPECTED[phase]["covers"])
        for v in VARIANTS:
            actual = {i for i, (a, b) in enumerate(zip(before.frames[v], after.frames[v])) if a != b}
            expected = EXPECTED[phase]
            allowed = set(range(*expected["frame_range"])) if phase != "effect" and v in expected["variants"] else set()
            assert actual == allowed, (phase, v, len(actual))
        log.append(dict(stage=phase, measured_s=elapsed, **result))
        print(item, phase, result["counts"], flush=True)
    sdk.export(output/"outbox")
    copied = shutil.copytree(output/"outbox", output/"移机 复验")
    result = Campaign.verify_export(copied, ocr_model=ocr)
    assert result["decoded_frames"] == 1500 and result["covers_verified"] == 6
    assert not result["other_price_hits"]
    write_json(output/"acceptance.json", dict(schema_version=1, rounds=log, delivery=result,
                                             source_manifest=sha(manifest), independent_agent_run=False))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--sources", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--product", choices=tuple(CATALOG), default="board")
    cli.add_argument("--ocr-model", type=Path)
    args = cli.parse_args()
    exercise(args.sources.resolve(), args.out.resolve(), args.product, args.ocr_model)
