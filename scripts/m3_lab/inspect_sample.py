"""Blind inspection. This process receives only a film, per-event evidence and an optional OCR model."""
from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
from time import perf_counter

from PIL import Image

from app.core.word_rules import banned_terms
from app.studio.campaign.constraints import intersects
from app.studio.campaign.ocr import PriceReader
from app.studio.campaign.pixels import (GLYPH_LIMIT, PRICE_LIMIT, REGISTRATION_LIMIT,
                                        mae, opaque_error, price_error)
from app.studio.media import Media
from app.studio.models import Spec
from app.studio.project import check_file, local, read_json, write_json


def load(root, name):
    if not name:
        return None
    with Image.open(local(root, name)) as source:
        return source.copy()


def check(event, frames, overlay, reference, amount, ocr, level):
    failures, missing, evidence = set(), set(), {}
    if intersects(event["protected"], event["platform"], event["clearance"]):
        failures.add("clearance")
    if banned_terms(event["copy"]):
        failures.add("R6")
    if reference is None:
        missing.add("unregistered_print")
    if amount is None and not ocr:
        missing.add("no_price_template")
    if level:
        def gate(key, series, limit):
            peak = max(series)
            if peak > limit:
                failures.add(key)
            evidence[key] = dict(peak=peak, frame=event["interval"][0]+series.index(peak), limit=limit)

        gate("logo", [opaque_error(f, (event["protected"], overlay)) for f in frames], GLYPH_LIMIT)
        if reference:
            gate("print", [mae(f.crop(event["mark_area"]), reference) for f in frames], REGISTRATION_LIMIT)
        if amount:
            gate("amount", [price_error(f, (event["price_area"], amount)) for f in frames], PRICE_LIMIT)
    if ocr:
        readings = [ocr.read(f, event["price_area"]) for f in frames]
        if any(r["status"] != "read" for r in readings):
            missing.add("uncertain_digits")
        if any(r["status"] == "read" and r["text"] != event["amount"] for r in readings):
            failures.add("ocr_price")
        evidence["ocr"] = [dict(text=r["text"], confidence=r["confidence"]) for r in readings]
    status = "flag" if failures else "unknown" if missing else "pass"
    return dict(status=status, rules=sorted(failures), unavailable=sorted(missing), measurements=evidence)


def inspect(source, destination, model):
    root = source.resolve()
    batch = read_json(root/"blind.json")
    media = Media.discover()
    film = check_file(root, batch["video"], batch["video_sha256"])
    w, h = batch["size"]
    canvas = Spec(width=w, height=h, fps=[25, 1])
    media.probe(film, canvas, batch["frames"])
    start = perf_counter()
    reader = PriceReader(model) if model else None
    cold = perf_counter()-start
    result = dict(schema_version=1, source=batch["video_sha256"], frames=batch["frames"],
                  cold_s=cold, model_sha256=reader.signature if reader else None, common_decode_load_s=0.)
    overlay = load(root, "overlay.png")
    layers = ["rules", "pixels"]+(["ocr"] if reader else [])
    methods = {name: dict(seconds=0., outcomes={}, ocr_calls=0, provider_calls=0, usd=0) for name in layers}
    index = 0
    with closing(media.rgb(film, canvas)) as stream:
        for order, event in enumerate(batch["events"]):
            begin, end = event["interval"]
            assert begin == index and end > begin
            start = perf_counter()
            reference = load(root, event["mark_ref"])
            amount = load(root, event["glyph_ref"])
            frames = [next(stream) for _ in range(end-begin)]
            result["common_decode_load_s"] += perf_counter()-start
            # Rotate scoring order. Every layer sees precisely the same decoded pixels.
            for j in range(len(layers)):
                level = (order+j) % len(layers)
                method = methods[layers[level]]
                started = perf_counter()
                verdict = check(event, frames, overlay, reference, amount, reader if level == 2 else None, level)
                method["seconds"] += perf_counter()-started
                method["outcomes"][event["uid"]] = verdict
                if level == 2:
                    method["ocr_calls"] += len(frames)
            index = end
        assert next(stream, None) is None and index == batch["frames"]
    result["methods"] = methods
    write_json(destination, result)
    print({k: v["seconds"] for k, v in methods.items()})


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--source", required=True, type=Path)
    cli.add_argument("--record", required=True, type=Path)
    cli.add_argument("--ocr-model", type=Path)
    cmd = cli.parse_args()
    inspect(cmd.source, cmd.record, cmd.ocr_model)
