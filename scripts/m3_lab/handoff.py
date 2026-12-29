"""Make isolated copies and test fresh-session work against a withheld decoded trajectory."""
from __future__ import annotations

import argparse
import shutil
import tempfile
from pathlib import Path

from app.studio.campaign.drawing import Artwork, VARIANTS
from app.studio.media import Media
from app.studio.models import StudioError
from app.studio.project import check_file, local, read_json, sha, write_json
from .results import rows_for
from .trial import GROUPS, spec

ASSIGNMENT = {"variant": "B-v", "shot": "detail", "offset": -26}


def prepare(lab, base, teams):
    sealed = {team: {} for team in teams}
    for side in teams:
        for row in rows_for(lab, side):
            if row["stage"] != "delivery":
                continue
            root = local(lab/"arms"/side, row["folder"])
            dest = base/side/"input"/row["product"]
            shutil.copytree(root, dest)
            signature = sha(root/"manifest.json")
            assert sha(dest/"manifest.json") == signature
            sealed[side][row["product"]] = signature
    write_json(base/"brief.json", dict(schema_version=1, assignment=ASSIGNMENT, groups=list(teams),
                                        approved_manifests=sealed,
                                        requirement="all non-target YUV unchanged and all six covers unchanged"))


def _check(lab, base, side, item, media):
    parent = base/side/"input"/item
    updated = base/side/"output"/item
    # An operator may deliver the checked revision directory or its sealed export.
    if (updated/"HEAD").is_file():
        updated = local(updated, "revisions/"+read_json(updated/"HEAD")["revision"])
    original = next(r for r in rows_for(lab, side) if r["stage"] == "delivery" and r["product"] == item)
    source = local(lab/"arms"/side, original["folder"])
    approved = read_json(base/"brief.json")["approved_manifests"][side][item]
    check_file(source, "manifest.json", approved)
    sealed = check_file(parent, "manifest.json", approved)
    for name, signature in read_json(sealed, external=True)["files"].items():
        check_file(parent, name, signature)
    for variant, hashes in original["movies"].items():
        check_file(parent, "videos/"+variant+".mp4", hashes["mp4_sha256"])
        check_file(parent, "covers/"+variant+".png", hashes["cover_sha256"])
    if (updated/"manifest.json").is_file():
        listing = read_json(updated/"manifest.json", external=True)["files"]
        for name, checksum in listing.items():
            check_file(updated, name, checksum)
        actual = {p.relative_to(updated).as_posix() for p in updated.rglob("*") if p.is_file()}
        if actual != {*listing, "manifest.json"}:
            raise ValueError("Unlisted files in new handoff bundle")
    elif (updated/"receipt.json").is_file():
        for name, checksum in read_json(updated/"receipt.json")["files"].items():
            check_file(updated, name, checksum)
    else:
        raise ValueError("Missing delivery manifest or revision receipt")
    kit = lab/"inputs"/item
    template = Artwork.from_folder(read_json(kit/"campaign.json"), kit)
    with tempfile.TemporaryDirectory() as d:
        clip = Path(d)/"check.mp4"
        media.encode(clip, template.frames("B-v", "detail", offset=ASSIGNMENT["offset"]), spec("B-v"))
        reference = media.frame_hashes(clip, 90)
    scores = {}
    for v in VARIANTS:
        film = updated/"videos"/(v+".mp4")
        media.probe(film, spec(v), 250, starts=(0, 75, 165))
        previous = media.frame_hashes(parent/"videos"/(v+".mp4"), 250)
        new = media.frame_hashes(film, 250)
        expected = previous[:75]+reference+previous[165:] if v == "B-v" else previous
        scores[v] = dict(total_frames=len(new), changed=sum(a != b for a, b in zip(previous, new)),
                         unexpected=sum(a != b for a, b in zip(expected, new)),
                         sha256=sha(film), cover_same=sha(parent/"covers"/(v+".png")) ==
                         sha(updated/"covers"/(v+".png")))
    passed = all(v["unexpected"] == 0 and v["cover_same"] for v in scores.values())
    return dict(status="pass" if passed else "fail", results=scores)


def verify(lab, base, teams, record):
    media = Media.discover()
    runs = {}
    for side in teams:
        runs[side] = {}
        for item in ("board", "keyboard", "slim"):
            try:
                trial = _check(lab, base, side, item, media)
            except (OSError, RuntimeError, ValueError, StudioError) as exc:
                trial = dict(status="fail", error=str(exc))
            runs[side][item] = trial
            print(side, item, trial["status"], flush=True)
    write_json(record, dict(schema_version=1, assignment=ASSIGNMENT, outcomes=runs))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--base", type=Path, required=True)
    p.add_argument("--team", choices=GROUPS)
    p.add_argument("--record", type=Path)
    a = p.parse_args()
    groups = [a.team] if a.team else GROUPS
    if a.record:
        verify(a.root.resolve(), a.base.resolve(), groups, a.record)
    else:
        prepare(a.root.resolve(), a.base.resolve(), groups)
