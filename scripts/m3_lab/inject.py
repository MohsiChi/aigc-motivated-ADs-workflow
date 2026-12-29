"""Lab-only fault maker. Ground truth leaves the process through a private path."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from time import perf_counter

from app.studio.campaign.drawing import Artwork, VARIANTS
from app.studio.media import Media
from app.studio.project import sha, write_json
from .seed import ORDERS, key, spec

WINDOW = {"board": (106, 130), "keyboard": (112, 142), "slim": (96, 126)}


def ripple(image, bounds, phase):
    # A misplaced refraction pass after (instead of behind) the rigid layer.
    # Translate short horizontal strips of the original. No inserted indicators.
    left, top, right, bottom = bounds
    w, h = right-left, bottom-top
    result = image.copy()
    for y in range(top-2, bottom+2):
        wave = round(.29*w*math.sin(phase+2*math.pi*(y-top)/h))
        source = image.crop((left+wave, y, right+wave, y+1))
        result.paste(source, (left, y))
    return result


def render(art, variant, opts, item):
    start, end = WINDOW[item]
    for index in range(art.doc["lengths"][1]):
        v = art.layout(variant, "detail", index, **opts)
        frame = art.draw(v)
        global_frame = art.doc["lengths"][0]+index
        if start <= global_frame < end:
            frame = ripple(frame, art.landmark(v), .37*index)
        yield frame


def prepare(root, item):
    then = perf_counter()
    media = Media.discover()
    folder = root/"inputs"/item
    work = root/"injections"/item
    work.mkdir(parents=True, exist_ok=False)
    ref = root/"reference"/item
    private = root/"truth"/item
    private.mkdir(parents=True, exist_ok=False)
    art = Artwork.from_folder(json.loads((folder/"campaign.json").read_text("utf8")), folder)
    done = ORDERS[item][:ORDERS[item].index("effect")]
    affected, truth = {}, {}
    for variant in VARIANTS:
        opening, _ = key(variant, "open", done)
        closing, _ = key(variant, "offer", done)
        middle, opts = key(variant, "detail", done)
        file = private/(middle+".mp4")
        if middle not in affected:
            frames = media.encode(file, render(art, variant, opts, item), spec(variant))
            assert len(frames) == 90
            affected[middle] = sha(file)
        out = work/(variant+".mp4")
        media.join([ref/(opening+".mp4"), file, ref/(closing+".mp4")], out, spec(variant))
        media.probe(out, spec(variant), 250, starts=(0, 75, 165))
        truth[variant] = dict(sha256=sha(out), interval=list(WINDOW[item]), effect="ripple")
    write_json(private/"events.json", dict(schema_version=1, events=truth, elapsed=perf_counter()-then,
                                           report=dict(variant="A-v", frame=119)))
    print(item, len(truth), round(perf_counter()-then, 2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    for product in ORDERS:
        prepare(args.root, product)
