"""Shuffle side assignment, hide filenames and produce judgment sheets from actual frames."""
from __future__ import annotations

import argparse
import json
import random
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.studio.campaign.drawing import VARIANTS
from app.studio.media import Media
from app.studio.project import local, read_json, sha, write_json
from .results import rows_for
from .trial import GROUPS, spec


def anonymous_sheet(media, movie, cover, variant):
    picked = []
    indices = {10, 62, 116, 215}
    for index, frame in enumerate(media.rgb(movie, spec(variant))):
        if index in indices:
            picked.append(frame)
    with Image.open(cover) as art:
        picked.append(art.convert("RGB"))
    assert len(picked) == len(indices)+1
    return [ImageOps.contain(im, (284, 358), Image.Resampling.LANCZOS) for im in picked]


def prepare(lab, out, key):
    rng = random.SystemRandom()
    selected = {}
    for team in GROUPS:
        for row in rows_for(lab, team):
            if row["stage"] == "delivery":
                selected[team, row["product"]] = local(lab/"arms"/team, row["folder"])
    work = [(i, v) for i in ("board", "keyboard", "slim") for v in VARIANTS]
    rng.shuffle(work)
    swap = [0, 1]*(len(work)//2)
    rng.shuffle(swap)
    out.mkdir(parents=True, exist_ok=False)
    truth, shown = {}, {}
    media = Media.discover()
    font = ImageFont.load_default(size=21)
    for i, ((product, variant), order) in enumerate(zip(work, swap), 1):
        item = f"P{i:02d}"
        folder = out/item
        folder.mkdir()
        sheet = Image.new("RGB", (1504, 798), "#101D20")
        draw = ImageDraw.Draw(sheet)
        draw.text((14, 10), item, font=font, fill="#E5FE9E")
        for j, name in enumerate(["F010", "F062", "F116", "F215", "COVER"]):
            draw.text((205+j*286, 10), name, anchor="mt", font=font, fill="#C9DBD7")
        evidence = {}
        for r, label in enumerate(("X", "Y")):
            side = GROUPS[(r+order) % 2]
            source = selected[side, product]
            movie = folder/(label+".mp4")
            cover = folder/(label+".png")
            shutil.copyfile(source/"videos"/(variant+".mp4"), movie)
            shutil.copyfile(source/"covers"/(variant+".png"), cover)
            grid = anonymous_sheet(media, movie, cover, variant)
            draw.text((16, 207+380*r), label, font=font, fill="#F5F6EE")
            for j, image in enumerate(grid):
                sheet.paste(image, (205+286*j-image.width//2, 218+r*380-image.height//2))
            evidence[label] = dict(arm=side, film=sha(movie), cover=sha(cover))
        sheet.save(folder/"view.jpg", quality=96, subsampling=0)
        truth[item] = dict(product=product, variant=variant, files=evidence)
        shown[item] = dict(sheet=f"{item}/view.jpg", choices=["X", "Y", "tie"])
        print(item, flush=True)
    write_json(out/"review.json", dict(schema_version=1, pairs=shown))
    write_json(key, dict(schema_version=1, mapping=truth))


def score(key, responses):
    mapping = read_json(key)["mapping"]
    review = read_json(responses, external=True)["pairs"]
    if set(review) != set(mapping):
        raise ValueError("Missing ratings")
    scores = {k: dict(approved=0, preferred=0) for k in GROUPS}
    ties = 0
    for sample, assessment in review.items():
        data = mapping[sample]["files"]
        choice = assessment["choice"]
        if choice not in ("X", "Y", "tie"):
            raise ValueError("Invalid blind preference")
        ties += int(choice == "tie")
        for label in ("X", "Y"):
            assert type(assessment[label]) is bool
            group = scores[data[label]["arm"]]
            group["approved"] += int(assessment[label])
            group["preferred"] += int(choice == label)
    return dict(schema_version=1, pairs=len(mapping), ties=ties, groups=scores,
                decision_hash=sha(responses), key_hash=sha(key), reviewer="independent_agent")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--responses", type=Path)
    a = p.parse_args()
    if a.responses:
        print(json.dumps(score(a.key, a.responses)))
    else:
        prepare(a.root.resolve(), a.out, a.key)
