"""Clean controls for event-level QA. Prices are synthetic test tokens, never offers."""
from __future__ import annotations

import random

from PIL import Image, ImageDraw, ImageFont

from app.studio.examples.pinlab import DOCS, LICENSE
from app.studio.project import sha

CHECKSUMS = {
    "4-model-b.jpg": "944a890d6f2e4fa26fe4b033f5f9c798c36e1a049377f39c6bce4d520ace6022",
    "3-model-b.jpg": "ac44be189f468bd6cc06f49e673a13b4cb004250957c98d0bf0b9b4f44f9d294",
    "rpi5.jpg": "ce66c581ac2d3ddac19300ff11978a62427b05c568848e55b1fa1e1ca27da43e",
    "zero.jpg": "9ff584a386b082b7aa638787ef93dacb7d702c74ce153edca104b57be21e31d2",
    "BarlowCondensed-Bold.ttf": "e476562ec9c1e16cf16475895b511f08c804f438cc9a9f80a44ea50a0eeb5b65",
    "Barlow-OFL.txt": "186d750eb496a4c17a76385f82be6aea2ac1cf2de074a811d63786cf374ea73f",
}

# Local coordinates of the printed symbol on the source photographs.
SOURCES = {
    "calibration": [("4-model-b.jpg", 596, 513)],
    "heldout": [("3-model-b.jpg", 827, 444), ("rpi5.jpg", 565, 787), ("zero.jpg", 1093, 665)],
}
CATEGORIES = ("clearance", "copy", "ripple", "missing_logo", "stale_price",
              "retypeset_price", "unreferenced_print")
WIDTH, HEIGHT = 640, 512
LENGTH = 8


def pairs(source, split, logo):
    rng = random.Random(419 if split == "calibration" else 731)
    for filename, cx, cy in SOURCES[split]:
        path = source/filename
        with Image.open(path) as original:
            raw = original.convert("RGB")
        ratio = 512/raw.width
        product = raw.resize((512, round(ratio*raw.height)), Image.Resampling.LANCZOS)
        region = [64+round(cx*ratio)-24, 73+round(cy*ratio)-17,
                  64+round(cx*ratio)+24, 73+round(cy*ratio)+17]
        for rep in range(2 if split == "calibration" else 3):
            for category in CATEGORIES:
                bg = rng.choice(["#FCF6E9", "#DAF8E5", "#F4F6FB"])
                view = Image.new("RGB", (WIDTH, HEIGHT), bg)
                view.paste(product, (64, 73))
                draw = ImageDraw.Draw(view)
                font = ImageFont.truetype(str(source/"SpaceGrotesk.ttf"), 23)
                draw.text((36, 486), "TEST  /  "+filename[:-4].upper(), fill="#204039", font=font, anchor="ls")
                view.paste(logo, (36, 16), logo)
                platform = [460, 16, 602, 56]
                claim = "无线网络"
                f = ImageFont.truetype(str(source/"NotoSansSC.ttf"), 22)
                f.set_variation_by_axes([670])
                draw.text((303, 481), claim, anchor="ms", font=f, fill="#19312E")
                number = str(rng.randint(12, 97))
                old = str(int(number)-7)
                size = 42+rep
                unknown_font = category == "retypeset_price"
                face = ("NotoSansSC.ttf" if rep % 2 else "BarlowCondensed-Bold.ttf") if unknown_font else "SpaceGrotesk.ttf"
                typeface = ImageFont.truetype(str(source/face), size)
                if face == "SpaceGrotesk.ttf":
                    typeface.set_variation_by_axes([700])
                if face == "NotoSansSC.ttf":
                    typeface.set_variation_by_axes([440+rep*135])
                # Save an immutable patch and active text. The actual raster is a separate input.
                amount = Image.new("RGBA", (112, 48))
                ImageDraw.Draw(amount).text((56, 24), number, fill="#173733", font=typeface, anchor="mm")
                view.paste(amount, (482, 457), amount)
                metadata = dict(amount=number, copy=claim, protected=[36, 16, 180, 55], platform=platform,
                                clearance=12, price_area=[482, 457, 594, 505], mark_area=region,
                                source=(DOCS.replace("/raspberry-pi/", "/sbcs/") if filename == "rpi5.jpg"
                                        else DOCS)+filename, photo_sha256=sha(path), credit="Raspberry Pi Ltd",
                                license=LICENSE, mock_prices=True, currency="test_token")
                if category == "unreferenced_print":
                    metadata["mark_area"] = None
                yield category, view, metadata, logo, (None if unknown_font else amount), (
                    region, old, typeface, f, bg)
