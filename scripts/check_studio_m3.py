"""Re-open a release and independently read every displayed price, if an OCR is supplied."""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.studio import Campaign
from app.studio.campaign.constraints import artwork
from app.studio.campaign.drawing import VARIANTS
from app.studio.campaign.ocr import PriceReader
from app.studio.campaign.repository import paths
from app.studio.campaign.schema import Manifest, Settings, spec
from app.studio.media import Media
from app.studio.models import require
from app.studio.project import read_json, sha, write_json
from app.studio.timeline.render import read_frames


class LocalReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = set()

    def handle_starttag(self, tag, attributes):
        for key, value in attributes:
            if key in {"href", "src", "poster"}:
                self.links.add(value)


def links(folder):
    count = 0
    for page in sorted(folder.rglob("*.html")):
        parser = LocalReferences()
        parser.feed(page.read_text("utf8"))
        for raw in sorted(parser.links):
            url = urlsplit(raw)
            if url.scheme == "https" or not url.path:
                continue
            target = (page.parent/unquote(url.path)).resolve()
            require(not url.scheme and not url.netloc and target.is_relative_to(folder)
                    and target.is_file(), "审片页缺少本地资源", file=str(page), link=raw)
            count += 1
    return count


def read_prices(bundle, reader):
    """Do not infer one branch's OCR from a shared tail. Read the six delivered files."""
    media = Media.discover()
    project = read_json(bundle/"project.json")
    doc = Manifest.model_validate(project["manifest"])
    settings = Settings.model_validate(project["settings"])
    art = artwork(doc, paths(bundle, doc))
    price = doc.facts.price(settings.price_id)
    results = {}
    for variant in VARIANTS:
        seen = []
        movie = bundle/"videos"/(variant+".mp4")
        start, count = doc.starts[2], doc.lengths[2]
        view = art.layout(variant, "offer", 0, **settings.options(variant, "offer"))
        amount = art.boxes(view)["amount"]
        cover = project["covers"][variant]

        def observe(kind, image, box, frame):
            values = reader.read(image, box)
            seen.append(dict(kind=kind, frame=frame, text=values["text"], status=values["status"],
                             confidence=values["confidence"], matches=values["status"] == "read"
                             and values["text"] == str(price.amount)))

        with closing(read_frames(media, movie, spec(variant), start, count)) as frames:
            for i, image in enumerate(frames):
                observe("video", image, amount, start+i)
        if cover["price_id"]:
            region = tuple(c-cover["crop"][n % 2] for n, c in enumerate(amount))
            with Image.open(bundle/"covers"/(variant+".png")) as im:
                observe("cover", im, region, cover["frame"])
        require(len(seen) == count+int(bool(cover["price_id"])), "价格复核缺帧")
        results[variant] = seen
    samples = [r for group in results.values() for r in group]
    return dict(schema_version=1, readings=results, expected=price.amount,
                model_sha256=reader.signature, movie_frames=sum(r["kind"] == "video" for r in samples),
                cover_images=sum(r["kind"] == "cover" for r in samples),
                matches=sum(r["matches"] for r in samples), uncertain=sum(r["status"] == "unknown" for r in samples),
                failures=sum(not r["matches"] for r in samples), minimum_confidence=min(r["confidence"] for r in samples))


def check(root, record, model=None):
    reader = PriceReader(model) if model else None
    deliveries = {}
    for item in ("board", "keyboard", "slim"):
        bundle = root/"campaigns"/item
        report = Campaign.verify_export(bundle)
        report["manifest"] = sha(bundle/"manifest.json")
        if reader:
            report["exhaustive_ocr"] = read_prices(bundle, reader)
        deliveries[item] = report
        print(item, report["decoded_frames"], report["covers_verified"],
              report.get("exhaustive_ocr", {}).get("matches", "OCR disabled"), flush=True)
    result = dict(schema_version=1, deliveries=deliveries, local_references=links(root),
                  human_review=False)
    write_json(record, result)
    if reader:
        require(all(r["exhaustive_ocr"]["failures"] == 0 for r in deliveries.values()),
                "OCR 存在待核对的金额条目", code="OCR_REVIEW", record=str(record))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--ocr-model", type=Path)
    args = parser.parse_args()
    result = check(args.root.resolve(), args.record, args.ocr_model)
    print(json.dumps({"local_links": result["local_references"], "status": "verified"}))
