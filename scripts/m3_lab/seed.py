"""Freeze identical footage, motion design and inputs BEFORE assigning groups.

Run from the repository root as python -m scripts.m3_lab.seed. Nothing in
this directory is used by the production editor or its detection routines.
"""
import argparse
import json
import shutil
from pathlib import Path
from time import perf_counter

from app.studio.campaign import drawing
from app.studio.campaign.drawing import Artwork, SHOTS, SIZES, VARIANTS
from app.studio.examples.pinlab import CATALOG, build
from app.studio.media import Media
from app.studio.models import Spec
from app.studio.project import sha, write_json

ORDERS = {
    "board": ["local", "price", "effect", "delivery"],
    "keyboard": ["price", "effect", "local", "delivery"],
    "slim": ["effect", "local", "price", "delivery"],
}

# The pre-registered task protocol is independent of either group's implementation.
EXPECTED = {
    "local": {"variants": ["A-v"], "shot": "detail", "layers": ["caption"], "covers": [],
              "offset": -40, "frame_range": [75, 165]},
    "price": {"variants": list(VARIANTS), "shot": "offer", "layers": ["currency", "amount", "edition"],
              "covers": ["A-s", "B-v"], "price": "update", "frame_range": [165, 250]},
    "effect": {"variants": list(VARIANTS), "shot": "detail", "layers": ["light"],
               "covers": [], "result": "recover exact approved pictures", "approval_gate": True},
    "delivery": {"variants": [v for v in VARIANTS if v.endswith("s")], "shot": "offer",
                 "layers": ["logo"], "covers": ["A-s"], "exclusion": [141, 29, 356, 113],
                 "dock": "center", "frame_range": [165, 250]},
}


def spec(variant):
    w, h = SIZES[variant[-1]]
    return Spec(width=w, height=h, fps=[25, 1])


def key(variant, shot, done):
    shape = variant[-1]
    if shot == "open":
        return variant+"-open", {}
    if shot == "detail":
        if "local" in done and variant == "A-v":
            return "v-raised", {"offset": EXPECTED["local"]["offset"]}
        return shape+"-detail", {}
    price = "update" if "price" in done else "launch"
    dock = "center" if shape == "s" and "delivery" in done else "left"
    return f"{shape}-{price}-{dock}", dict(price=price, dock=dock)


def build_phase(media, art, private, start, done, library):
    then = perf_counter()
    for variant in VARIANTS:
        cache, rows = [], []
        for shot, length in zip(SHOTS, art.doc["lengths"]):
            name, args = key(variant, shot, done)
            clip = private/(name+".mp4")
            if name not in library:
                mark = perf_counter()
                produced = media.encode(clip, art.frames(variant, shot, **args), spec(variant))
                assert len(produced) == length
                media.probe(clip, spec(variant), length)
                library[name] = dict(key=name, yuv=media.frame_hashes(clip, length),
                                     sha256=sha(clip), seconds=perf_counter()-mark)
                print(art.doc["project_id"], name, round(perf_counter()-mark, 2), flush=True)
            cache.append(clip)
            rows.extend(library[name]["yuv"])
        if not done:
            file = start/(variant+".mp4")
            media.join(cache, file, spec(variant))
            media.probe(file, spec(variant), len(rows), starts=(0, 75, 165))
            assert media.frame_hashes(file, len(rows)) == rows
    return perf_counter()-then


def make(base, dest, item):
    then = perf_counter()
    root = dest/"inputs"/item
    private = dest/"reference"/item
    private.mkdir(parents=True, exist_ok=False)
    path = build(base, root, item)
    shutil.copyfile(drawing.__file__, root/"drawing.py")
    art = Artwork.from_folder(json.loads(path.read_text("utf8")), root)
    media, library = Media.discover(), {}
    (root/"film").mkdir()
    done, seconds = [], {}
    for phase in ["start", *ORDERS[item]]:
        if phase != "start":
            done.append(phase)
        seconds[phase] = build_phase(media, art, private, root/"film", done, library)
    files = {p.relative_to(root).as_posix(): sha(p) for p in sorted(root.rglob("*")) if p.is_file()}
    write_json(root/"fingerprints.json", dict(schema_version=1, files=files))
    write_json(private/"reference.json", dict(schema_version=1, shots=library, times=seconds,
                                             source=sha(root/"fingerprints.json"), total_s=perf_counter()-then,
                                             tools=media.versions))
    print("prepared", item, seconds, flush=True)


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--sources", type=Path, required=True)
    args.add_argument("--root", type=Path, required=True)
    args.add_argument("--product", choices=tuple(CATALOG))
    p = args.parse_args()
    p.root.mkdir(parents=True, exist_ok=True)
    if not (p.root/"protocol.json").exists():
        write_json(p.root/"protocol.json", dict(schema_version=1, scope=EXPECTED, order=ORDERS,
                                               renderer=sha(Path(drawing.__file__))))
    for item in [p.product] if p.product else ORDERS:
        make(p.sources, p.root, item)


if __name__ == "__main__":
    main()
