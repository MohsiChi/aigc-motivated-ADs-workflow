"""Read-only capability checks, numeric contracts and dependency planning."""
import json
import math

import pytest
from pydantic import ValidationError

from app.studio import StudioError
from app.studio.__main__ import dispatch
from app.studio.timeline.rigid import intervals, percentile, similarity
from app.studio.timeline.schema import Manifest, edit
from app.studio.timeline.timing import center, durations, segments


@pytest.mark.parametrize("seconds,fps,expected", [
    ([2.02, 2.02, 2.02], [25, 1], [51, 50, 51]),
    ([3, 8, 4], [25, 1], [75, 200, 100]),
    ([1, 1, 1], [24000, 1001], [24, 24, 24]),
    ([.5, .5, .5], [1, 1], None),
])
def test_cumulative_timing(seconds, fps, expected):
    if expected is None:
        with pytest.raises(StudioError, match="帧"):
            durations(seconds, fps)
    else:
        assert durations(seconds, fps) == expected


def test_heldout_similarity_and_percentiles():
    def pose(p):
        return (70-2*p[1], 34+2*p[0])

    points = [(4, 13), (50, 38), (40, 39), (1, 13)]
    fit = similarity(points, list(map(pose, points)))
    for i in range(25):
        p = [math.sin(i)*100, 5*math.cos(i)]
        assert fit(p) == pytest.approx(pose(p))
    assert intervals([2, 3, 2, 5, 0, 6]) == [[0, 1], [2, 4], [5, 7]]
    assert percentile(list(range(1, 101))) == 95 and percentile([]) is None


def test_overlaps_cover_every_frame_once(m2_manifest):
    data = json.loads(m2_manifest.read_text("utf8"))
    m = Manifest.model_validate(data)
    parts = segments(m)
    assert [(p.key, p.start, p.end) for p in parts] == [
        ("body:A", 0, 6), ("relay:light", 6, 11), ("body:B", 11, 19), ("body:C", 19, 26)]
    t = m.transitions[0]
    assert center(t, 0) == tuple(t.outgoing.center)
    assert center(t, 4) == tuple(t.incoming.center)
    assert parts[1].foreground(1)[0].id == "A"
    assert parts[1].foreground(2)[0].id == "B"
    # Valid when the middle scene consists entirely of the two adjacent handles.
    data["scenes"][2]["length"] = 10
    data["transitions"].append(dict(**{**data["transitions"][0], "id": "second", "left":"B",
                                       "right":"C", "overlap":8}))
    data["expected_frames"] = 21
    timeline = segments(Manifest.model_validate(data))
    assert all(p.length > 0 for p in timeline)
    assert [i for p in timeline for i in range(p.start,p.end)] == list(range(21))
    data["transitions"][1]["overlap"] = 9
    data["expected_frames"] -= 1
    with pytest.raises(ValidationError, match="handles"):
        Manifest.model_validate(data)


@pytest.mark.parametrize("what", ["duration", "reference", "duplicate", "unknown", "nonadjacent", "range",
                                  "version", "bad_id", "field", "odd", "bounds", "duplicate_relay"])
def test_malformed_manifest_rejected_before_writing(m2_manifest, what):
    data = json.loads(m2_manifest.read_text("utf8"))
    s, t = data["scenes"][0], data["transitions"][0]
    if what=="duration":
        data["expected_frames"]+=1
    if what=="reference":
        s["source"]="guide"
    if what=="duplicate":
        data["assets"].append(data["assets"][0])
    if what=="unknown":
        s["layers"][0]["effect"]="absent"
    if what=="nonadjacent":
        t["right"]="C"
    if what=="range":
        s["layers"][0]["end"]=12
    if what=="version":
        data["schema_version"]=True
    if what=="bad_id":
        s["id"]="../A"
    if what=="field":
        s["callback"]="unknown"
    if what=="odd":
        data["spec"]["width"]=21
    if what=="bounds":
        s["safe"]=[0,0,241,100]
    if what=="duplicate_relay":
        data["transitions"].append(dict(t,id="all"))
        data["expected_frames"]-=5
    with pytest.raises(ValidationError):
        Manifest.model_validate(data)


@pytest.mark.parametrize("bad", [
    None, [], {}, {"operation": []}, {"operation": "shell"},
    {"operation":"move_anchor","center":[1,2,3]}, {"operation":"restore","base_revision":"../a"},
    dict(schema_version=1, operation="set_effect", base_revision="r0001", amplitude_px=True,
         effect_id="e", expected_px=12, scope="local", authorized_scenes=["b"]),
])
def test_edit_whitelist(bad):
    with pytest.raises(StudioError) as e:
        edit(bad)
    assert e.value.code == "INVALID_REQUEST" and e.value.exit_code == 2


@pytest.mark.parametrize("args", [["create"], ["review"], ["restore","--root","x"], ["import-v1","--source","foo"],
                                  ["render-range","--start","3.5"],["plan","--root","foo"]])
def test_cli_requires_explicit_options(args):
    with pytest.raises(StudioError) as err:
        dispatch(args)
    assert err.value.code == "USAGE"
