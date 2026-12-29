"""Trial arithmetic is checked independently of footage or the optional recognizer."""
import pytest

from app.studio.campaign.drawing import VARIANTS
from app.studio.project import read_json, sha, write_json
from scripts.m3_lab import blind
from scripts.m3_lab.publish import copy_delivery
from scripts.m3_lab.score import score
from scripts.m3_lab.seed import EXPECTED, ORDERS, key
from scripts.m3_lab.trace import timeline
from scripts.m3_lab.trial import SCHEDULE


def test_order_rotates_without_confusing_the_three_edits():
    assert len(SCHEDULE) == 15
    assert {order[0] for order in ORDERS.values()} == {"local", "price", "effect"}
    assert all(order[-1] == "delivery" and set(order) == set(EXPECTED) for order in ORDERS.values())


def test_approval_does_not_reset_work_clock():
    def event(at, seconds, status):
        return dict(complete=f"2026-01-01T00:00:{at:02d}.500+00:00",
                    received=f"2026-01-01T00:00:{at:02d}.000+00:00",
                    elapsed_s=seconds, judge_s=.5, result={"status": status})

    clock = dict(started="2026-01-01T00:00:00.000+00:00", index=2,
                 log=[event(5, 5.5, "approved"), event(10, 10.5, "accepted"), event(15, 5, "accepted")])
    assert timeline(clock).second == 15
    clock["log"][1]["elapsed_s"] = 5.0
    with pytest.raises(ValueError, match="Timing discontinuity"):
        timeline(clock)


def test_only_the_approved_slot_loses_its_shared_reference():
    assert key("A-v", "detail", [])[0] == key("C-v", "detail", [])[0]
    assert key("A-v", "detail", ["local"])[0] != key("C-v", "detail", ["local"])[0]
    assert key("A-v", "offer", ["price"])[0] == key("B-v", "offer", ["price", "local"])[0]
    assert key("B-s", "offer", ["price"])[0] != key("B-s", "offer", ["price", "delivery"])[0]


def test_inconclusive_is_neither_correct_nor_erased_from_recall():
    truth = {f"q{i}": dict(faulty=i < 3) for i in range(6)}
    status = ["flag", "pass", "unknown"]*2
    result = score(truth, {key: {"status": status[i]} for i, key in enumerate(truth)})
    assert (result["tp"], result["fp"], result["fn"], result["tn"]) == (1, 1, 1, 1)
    assert result["unknown"] == 2 and result["unknown_rate"] == 1/3
    assert result["precision"] == .5 and result["recall"] == 1/3
    blank = score(truth, {key: {"status": "unknown"} for key in truth})
    assert blank["precision"] is None and blank["recall"] == 0 and blank["unknown"] == 6


def test_blind_ties_are_not_counted_as_wins_and_incomplete_ballots_fail(tmp_path):
    key, votes = tmp_path/"key.json", tmp_path/"votes.json"
    items = {"j": {"files": {"X": {"arm": "direct"}, "Y": {"arm": "studio"}}},
             "k": {"files": {"X": {"arm": "studio"}, "Y": {"arm": "direct"}}}}
    write_json(key, dict(schema_version=1, mapping=items))
    vote = {"j": dict(choice="tie", X=True, Y=True)}
    write_json(votes, dict(schema_version=1, pairs=vote))
    with pytest.raises(ValueError, match="Missing ratings"):
        blind.score(key, votes)
    votes = tmp_path/"complete.json"
    vote["k"] = dict(choice="X", X=True, Y=False)
    write_json(votes, dict(schema_version=1, pairs=vote))
    result = blind.score(key, votes)
    assert result["ties"] == 1
    assert result["groups"]["direct"] == dict(approved=1, preferred=0)
    assert result["groups"]["studio"] == dict(approved=2, preferred=1)


def test_separate_acceptance_must_match_timed_media_byte_for_byte(tmp_path):
    lab = tmp_path/"lab"
    origin = lab/"arms"/"studio"/"handoff"/"board"
    rerun = tmp_path/"rerun"/"board"
    row = dict(folder="handoff/board", product="board", number=5, movies={})
    for part in (origin, rerun/"移机 复验"):
        listing = {}
        for v in VARIANTS:
            row["movies"][v] = {}
            for kind, ext, sig in (("videos", "mp4", "mp4_sha256"), ("covers", "png", "cover_sha256")):
                fn = f"{kind}/{v}.{ext}"
                file = part/fn
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(fn, "utf8")
                row["movies"][v][sig] = listing[fn] = sha(file)
        write_json(part/"manifest.json", dict(schema_version=1, files=listing))
    for name in ("acceptance.json", "blocked.json", "case.json", "scope.json"):
        write_json(rerun/name, {"schema_version": 1})
    out = tmp_path/"release"
    (out/"evidence").mkdir(parents=True)
    copy_delivery(lab, row, out, rerun.parent)
    proof = read_json(out/"evidence"/"engineering"/"board-equivalence.json")
    assert proof["same_movie_and_cover_bytes"] and not proof["time_replaced"]
    changed = rerun/"移机 复验"/"covers"/"C-s.png"
    changed.write_text("unrelated", "utf8")
    with pytest.raises(ValueError, match="differs from the original"):
        copy_delivery(lab, row, tmp_path/"other", rerun.parent)
    assert not (tmp_path/"other").exists()
