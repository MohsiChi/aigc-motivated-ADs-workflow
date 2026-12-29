"""Three offline, licensed test kits. This module never fetches a URL.

The listing is a local creative study, not a storefront. Photo coordinates are
annotations on the unmodified files of the Raspberry Pi documentation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DOCS = ("https://github.com/raspberrypi/documentation/blob/"
        "691dd2728542b8fe9942d92e195616a04547ee27/"
        "documentation/asciidoc/computers/raspberry-pi/images/")
SITE = "https://www.raspberrypi.com/"
FONTS = "https://github.com/google/fonts/tree/main/ofl/"
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"
SOURCES = {
    "3-model-b-plus.jpg": "e13da575472c42b72d86d803ec1c3da5340a5f407f4390c670085a546a1ee216",
    "400.jpg": "c5c3088a87cee1deb24bd8968e99cb274cdf2adba5510645d5bb71b06490e13c",
    "zero-w.jpg": "6a3553d717ff9da29746267ee7b5f15736d214b6306c30c35e4cf4c16c2f9df3",
    "SpaceGrotesk.ttf": "acad6de1fc93436f5c0f1f4137751ef04f1aea3063e7036535970ffcfbd79f72",
    "Space-OFL.txt": "564ce565c371c5e5bbf286006565a7c9aa55a9f56e7ca58d56e05d649dd61a72",
    "Noto-OFL.txt": "1c05c68c34f9708415aada51f17e1b0092d2cea709bf4a94cd38114f9e73d7d9",
    "NotoSansSC.ttf": "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da",
}


def _pins():
    # Project the two rows of pins onto the traced contour in the source photograph.
    points = []
    for i in range(20):
        x, y = round(701 + 28.91*i), round(241 + 10.44*i)
        points.extend([(x-3, y+55), (x-4, y+3), (x, y+1), (x+4, y+6), (x+7, y+42),
                       (x+13, y+38), (x+12, y-12), (x+15, y-17), (x+19, y-14),
                       (x+22, y+36), (x+24, y+40), (x+25, y+65)])
    return points


CATALOG = {
    "board": dict(
        filename="3-model-b-plus.jpg", model="3 Model B+", capacity="1 GB",
        feature="四核处理器", detail="1.4 GHz", claim="双频无线网络", tag="SINGLE BOARD",
        hooks=["一块板，打开想象", "近看每一处连接", "从工作台开始"],
        title="把想法接上电", summary="单板计算机",
        facts="products/raspberry-pi-3-model-b-plus/",
        prices=[(35, "2018-03", "raspberry-pi-3-model-bplus-sale-now-35"),
                (40, "2025-10", "5-10-price-increases-for-some-4gb-and-8gb-products")],
        landmark=[1101, 570, 1211, 650], focus=[753, 546],
        outline=[(234,670),(244,652),(385,520),(378,518),(378,506),(550,344),(566,351),
                 (633,287),(653,278),(676,278),(697,285), *_pins(),
                 (1292,506),(1295,497),(1301,501),(1302,509),(1329,517),(1331,506),
                 (1423,410),(1617,480),(1623,494),(1635,487),(1637,618),(1621,623),
                 (1618,644),(1623,648),(1541,735),(1537,731),(1491,781),(1497,792),
                 (1417,880),(1411,875),(1373,914),(1373,928),(1256,1059),(1246,1056),
                 (1230,1073),(1212,1081),(1191,1081),(840,942),(824,948),(799,942),
                 (776,919),(506,805),(478,795),(294,725),(290,718),(242,701),(234,691)],
    ),
    "keyboard": dict(
        filename="400.jpg", model="400", capacity="4 GB",
        feature="四核处理器", detail="64 BIT", claim="支持双屏输出", tag="KEYBOARD PC",
        hooks=["键盘里有台电脑", "藏在按键之间", "给桌面多点空间"],
        title="一键走进创造", summary="键盘电脑",
        facts="products/raspberry-pi-400/",
        prices=[(70, "2020-11", "raspberry-pi-400-the-70-desktop-pc"),
                (60, "2024-12", "raspberry-pi-500-and-raspberry-pi-monitor-on-sale-now")],
        landmark=[1508, 582, 1579, 634], focus=[954, 571],
        outline=[(111,491),(118,481),(452,275),(469,270),(489,272),(1823,648),
                 (1835,653),(1843,666),(1843,693),(1584,956),(1569,964),(1430,1004),
                 (1407,1005),(1365,992),(1362,985),(272,642),(263,644),(229,631),
                 (113,521),(111,512)],
    ),
    "slim": dict(
        filename="zero-w.jpg", model="Zero W", capacity="512 MB",
        feature="单核处理器", detail="1 GHz", claim="无线网络与蓝牙", tag="COMPACT BOARD",
        hooks=["小板，也有想法", "看见精细走线", "桌角的创造力"],
        title="让小创意联网", summary="微型单板机",
        facts="news/raspberry-pi-zero-w-joins-family/",
        prices=[(10, "2017-02", "raspberry-pi-zero-w-joins-family"),
                (15, "2022-12", "supply-chain-update-its-good-news")],
        landmark=[1118, 676, 1219, 736], focus=[747, 663],
        outline=[(287,659),(294,643),(522,411),(538,403),(558,398),(580,401),
                 (1422,700),(1446,713),(1452,729),(1451,749),(1427,782),(1426,788),
                 (1228,1012),(1210,1021),(1186,1025),(1173,1023),(1074,985),(1069,987),
                 (995,959),(994,954),(885,915),(880,917),(809,891),(806,886),
                 (301,696),(291,688)],
    ),
}


def wordmark(font: Path, dest: Path):
    img = Image.new("RGBA", (576, 156))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, 575, 155), 78, "#102C2C")
    for x, y in ((52, 52), (82, 34), (112, 52)):
        draw.rounded_rectangle((x, y, x+19, 103 if x != 82 else 121), 10, "#D6FC65")
    display = ImageFont.truetype(str(font), 106)
    display.set_variation_by_axes([700])
    draw.text((166, 78), "PINLAB", anchor="lm", fill="#FFFFF6", font=display)
    img.save(dest)


def build(source: Path, dest: Path, item: str):
    data = CATALOG[item]
    name = data["filename"]
    fonts = {"latin": ("SpaceGrotesk.ttf", "Space-OFL.txt", "spacegrotesk"),
             "copy": ("NotoSansSC.ttf", "Noto-OFL.txt", "notosanssc")}
    dest.mkdir(parents=True, exist_ok=False)
    assets = {}

    def include(key, file, kind, credit, license, url):
        if file in SOURCES:
            if hashlib.sha256((source/file).read_bytes()).hexdigest() != SOURCES[file]:
                raise ValueError(f"Source has changed: {file}")
            shutil.copyfile(source/file, dest/file)
        assets[key] = dict(path=file, sha256=hashlib.sha256((dest/file).read_bytes()).hexdigest(),
                           kind=kind, use="render" if kind != "notice" else "notice",
                           credit=credit, license=license, source=url)

    for key, (font, notice, slug) in fonts.items():
        include(key, font, "font", slug, "OFL-1.1", FONTS+slug)
        include(key+"_terms", notice, "notice", slug, "OFL-1.1", FONTS+slug+"/OFL.txt")
    include("product", name, "photo", "Raspberry Pi Ltd", LICENSE, DOCS+name)
    wordmark(dest/"SpaceGrotesk.ttf", dest/"pinlab.png")
    include("logo", "pinlab.png", "logo", "PINLAB · 虚构评测标识", LICENSE, "local:pinlab/1")
    facts = dict(
        sku=item, product="Raspberry Pi", model=data["model"], capacity=data["capacity"],
        descriptor=data["summary"], category=data["tag"], source=SITE+data["facts"],
        approved_claims=[data["feature"], data["detail"], data["claim"]],
        hooks=dict(zip("ABC", data["hooks"])), headline=data["title"], photo="product",
        outline=data["outline"], landmark=data["landmark"], focus=data["focus"],
        review_scope="local_study", approval="verified_public_records",
        prices=[dict(id=key, currency="USD", amount=value, effective=month,
                     source=SITE+"news/"+slug+"/", approved=True)
                for key, (value, month, slug) in zip(("launch", "update"), data["prices"])])
    brand = dict(id="pinlab", logo="logo", fonts={"latin": "latin", "copy": "copy"},
                 safe_px=32, clearance_px=12, background="#092D2D", accent="#D6FC65",
                 paper="#FCF7EB", highlight="#FF7040")
    # A frame must contain the whole product and each required object inside its 3:4 crop.
    picks = {"A-v": 62, "A-s": 224, "B-v": 218, "B-s": 65, "C-v": 60, "C-s": 134}
    manifest = dict(schema_version=1, project_id="pinlab-"+item, template="workbench/1",
                    assets=assets, brand=brand, facts=facts, lengths=[75, 90, 85],
                    price_id="launch", covers=picks)
    (dest/"campaign.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", "utf8")
    return dest/"campaign.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--product", choices=tuple(CATALOG), required=True)
    args = parser.parse_args()
    print(build(args.sources, args.destination, args.product))
