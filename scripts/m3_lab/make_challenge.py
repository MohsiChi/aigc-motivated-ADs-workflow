"""Generate blind events and private labels. Invoke separately from the inspector."""
from __future__ import annotations

import argparse
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw

from app.studio.examples.pinlab import wordmark
from app.studio.media import Media
from app.studio.models import Spec
from app.studio.project import sha, write_json
from .cards import CHECKSUMS, HEIGHT, LENGTH, SOURCES, WIDTH, pairs
from .inject import ripple


def mutation(category, original, meta, extra, frame):
    region, old, face, font, bg = extra
    image = original.copy()
    d = ImageDraw.Draw(image)
    if category == "clearance":
        meta["platform"] = [131, 15, 248, 57]
    elif category == "copy":
        meta["copy"] = "第一品牌"
        d.rectangle((230, 447, 383, 506), bg)
        d.text((303, 481), meta["copy"], font=font, anchor="ms", fill="#19312E")
    elif category in ("ripple", "unreferenced_print"):
        return ripple(image, region, frame*.55+math.pi/4)
    elif category == "missing_logo":
        d.rectangle((36, 16, 180, 55), bg)
    elif category in ("stale_price", "retypeset_price"):
        d.rectangle((482, 457, 594, 505), bg)
        d.text((538, 481), old, fill="#173733", font=face, anchor="mm")
    return image


def prepare(source, root, split):
    test = root/split/"inputs"
    labels = root/split/"truth"
    controls = root/split/"controls"
    for folder in (test, labels, controls):
        folder.mkdir(parents=True, exist_ok=False)
    wordmark(source/"SpaceGrotesk.ttf", test/"brand.png")
    with Image.open(test/"brand.png") as logo:
        sprite = logo.convert("RGBA").resize((144, 39), Image.Resampling.LANCZOS)
    sprite.save(test/"overlay.png")
    jobs = []
    rng = random.Random(121 if split == "calibration" else 577)
    for sequence, item in enumerate(pairs(source, split, sprite)):
        cat, image, data, _, amount, extra = item
        image.save(controls/(str(sequence)+".png"))
        if data["mark_area"]:
            patch = image.crop(data["mark_area"])
            data["mark_ref"] = "note-"+sha(controls/(str(sequence)+".png"))[:13]+".png"
            patch.save(test/data["mark_ref"])
        else:
            data["mark_ref"] = None
        data["glyph_ref"] = None
        if amount:
            data["glyph_ref"] = f"g-{rng.getrandbits(64):016x}.png"
            amount.save(test/data["glyph_ref"])
        for faulty in (False, True):
            jobs.append((sequence, cat, faulty, image, data.copy(), extra))
    rng.shuffle(jobs)
    events, truth = [], {}
    media = Media.discover()
    spec = Spec(width=WIDTH, height=HEIGHT, fps=[25, 1])

    def frames():
        for pos, (pair, category, faulty, original, meta, extra) in enumerate(jobs):
            uid = f"e{rng.getrandbits(64):016x}"
            truth[uid] = dict(category=category, faulty=faulty, pair=pair)
            for i in range(LENGTH):
                frame = mutation(category, original, meta, extra, i) if faulty else original.copy()
                d = ImageDraw.Draw(frame)
                d.rounded_rectangle(meta["platform"], 15, fill="#F26D39")
                x = meta["platform"][0]+21+i*3
                d.ellipse((x, 29, x+9, 38), fill="#FFF4DA")
                yield frame
            events.append(dict(uid=uid, interval=[pos*LENGTH, (pos+1)*LENGTH], **meta))

    film = test/"sample.mp4"
    encoded = media.encode(film, frames(), spec)
    media.probe(film, spec, len(jobs)*LENGTH)
    write_json(test/"blind.json", dict(schema_version=1, video=film.name, video_sha256=sha(film),
                                       events=events, size=[WIDTH, HEIGHT], frames=len(encoded)))
    write_json(labels/"truth.json", dict(schema_version=1, events=truth))
    print(split, len(jobs), len(encoded), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--root", required=True, type=Path)
    cli.add_argument("--sources", required=True, type=Path)
    p = cli.parse_args()
    for name, expected in CHECKSUMS.items():
        if sha(p.sources/name) != expected:
            raise ValueError(f"Source mismatch: {name}")
    for split in SOURCES:
        prepare(p.sources, p.root, split)
