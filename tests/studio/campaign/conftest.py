"""Portable test cards use the font packaged by Pillow, never the real product corpus."""
import json
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.studio import Campaign
from app.studio.campaign.drawing import VARIANTS
from app.studio.project import sha, write_json


def synthetic(folder: Path):
    folder.mkdir()
    board = Image.new("RGB", (700, 434), "#245e65")
    draw = ImageDraw.Draw(board)
    for x in range(18, 680, 32):
        draw.rectangle((x, 83, x+17, 147), "#E8BD57")
    for x in range(280, 364, 18):
        draw.rectangle((x, 183, x+7, 250), "#f3f4ec")
    board.save(folder/"raw.png")
    font = ImageFont.load_default(size=18)
    (folder/"font.ttf").write_bytes(font.font_bytes)
    logo = Image.new("RGBA", (192, 52), "#174341")
    ImageDraw.Draw(logo).text((12, 14), "MAKER", font=font, fill="#FEFEFA")
    logo.save(folder/"brand.png")
    files = {}
    for key, filename, kind in [("raw", "raw.png", "photo"), ("logo", "brand.png", "logo"),
                                ("en", "font.ttf", "font"), ("cn", "font.ttf", "font")]:
        files[key] = dict(kind=kind, path=filename, use="render", credit="Lab", license="operator_owned",
                          source="local:fixture", sha256=sha(folder/filename))
    doc = dict(schema_version=1, project_id="scope", template="workbench/1", assets=files,
               brand=dict(id="lab", logo="logo", fonts=dict(latin="en", copy="cn"), safe_px=22,
                          clearance_px=8, background="#0A2525", accent="#D6FC65", paper="#FFFCEE",
                          highlight="#FF6045"),
               facts=dict(sku="dev", product="Testing", model="T1", capacity="2 GB", descriptor="Board",
                          category="electronics", source="local:card", approved_claims=["CPU", "2 GHz", "WiFi"],
                          hooks={"A": "Beam", "B": "Macro", "C": "Bench"}, headline="Start now", photo="raw",
                          outline=[[8, 5], [689, 5], [689, 422], [8, 422]], landmark=[280, 180, 374, 252],
                          focus=[240, 202], review_scope="local_study", approval="operator_confirmed",
                          prices=[dict(id=n, amount=v, currency="USD", effective=d, source="local:card",
                                       approved=True) for n, v, d in [("early", 27, "2022-10"),
                                                                      ("late", 51, "2023-03")]]),
               lengths=[4, 5, 4], price_id="early",
               covers={v: (12 if v in ("B-s", "C-v") else 3) for v in VARIANTS})
    path = folder/"campaign.json"
    write_json(path, doc)
    return path


@pytest.fixture(scope="session")
def fixture_file(tmp_path_factory):
    return synthetic(tmp_path_factory.mktemp("kit")/"source kit")


@pytest.fixture()
def kit(tmp_path, fixture_file):
    root = shutil.copytree(fixture_file.parent, tmp_path/"原始 素材")
    file = root/"campaign.json"
    return file, json.loads(file.read_text("utf8"))


@pytest.fixture(scope="session")
def cold(tmp_path_factory, fixture_file):
    folder = tmp_path_factory.mktemp("cold")/"本地冷启动"
    Campaign.create(folder, fixture_file)
    return folder


@pytest.fixture()
def studio(tmp_path, cold):
    return Campaign(shutil.copytree(cold, tmp_path/"copy"))
