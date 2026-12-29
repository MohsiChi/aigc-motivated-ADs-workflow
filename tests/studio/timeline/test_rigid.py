"""Labeled geometry tests and a real H.264 benchmark with exact event matching."""
import math

import pytest
from PIL import Image

from app.studio.examples import rig_injections, rig_lab
from app.studio.timeline import rigid
from app.studio.timeline.schema import Rig


def observe(holdout, i, mode="target", fault=None):
    original, desc = rig_injections.test_object(holdout)
    ref = Rig(**dict(desc,reference=mode))
    transform=rig_lab.flight(i,holdout)
    clean=rig_lab.ground(i,holdout)
    expected=rig_lab.place_on(clean.copy(),original,transform)
    if fault:
        changed, x, y = rig_injections.damage(original,fault,i,holdout)
        actual=rig_lab.place_on(clean.copy(),changed,transform,x,y)
    else:
        actual=expected.copy()
    return rigid.measure(actual,ref,transform,original.size,clean=clean,expected=expected)


@pytest.mark.parametrize("mode",["target","fitted"])
@pytest.mark.parametrize("i",[0,27,54,75,109])
def test_curved_outline_survives_motion(mode,i):
    r=observe(False,i,mode)
    assert r["status"]=="passed" and r["max_px"]<.9
    assert r["shape_px"]<1.2 and r["anchor_count"]==4
    if mode=="fitted":
        assert len(r["target_or_fit_errors_px"])==15 and r["motion_px"] is None
    else:
        assert len(r["target_or_fit_errors_px"])==19 and r["motion_px"]<.8


def test_unsupported_projection_is_unknown():
    assert observe(False,30,"perspective")["status"]=="unknown"


@pytest.mark.parametrize("event",rig_injections.schedule(False))
def test_local_defect_and_translation_are_separate(event):
    row=observe(False,event["frames"][0],fault=event)
    assert rig_lab._classify(row)==event["kind"]
    if event["kind"]=="jitter":
        assert row["shape_px"]<1.
        assert row["motion_px"]==pytest.approx(math.hypot(*event["delta"]),abs=.4)
    if event["kind"]=="wave":
        assert row["motion_px"]<1.
        assert "RIG_DEFORMED" in row["issues"]


def test_missing_points_and_insufficient_contrast():
    _, data = rig_injections.test_object(False)
    rig=Rig(**data)
    blank=Image.new("RGB",(640,400))
    item=rigid.measure(blank,rig,rig_lab.flight(1,False),(280,256))
    assert item["issues"]==["RIG_LOST"] and len(item["missing"])==19
    assert rigid.edge_strength(blank, blank, blank, [(1,1)])==[]


@pytest.mark.media
def test_both_real_encoded_sets_have_precise_intervals(tmp_path):
    summary=rig_lab.build(tmp_path/"受控实验")
    assert summary["passed"]
    for name,row in summary["results"].items():
        scores=row["score"]
        assert scores["misses"]==scores["false_positives"]==scores["unknown"]==0
        assert scores["detected"]==(0 if name.endswith("clean") else 4)
        assert row["metrics"]["frames_checked"]==110
        if name.endswith("faults"):
            jitter=next(x for x in scores["events"] if x["kind"]=="jitter")
            assert jitter["metrics"]["duration_frames"]==1
