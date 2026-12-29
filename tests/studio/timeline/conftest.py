import shutil

import pytest
from PIL import Image

from app.studio import Studio
from app.studio.project import write_json


@pytest.fixture(scope="session")
def m2_manifest(tmp_path_factory):
    folder = tmp_path_factory.mktemp("素材 A")
    Image.new("RGB", (240, 180), "#152a47").save(folder/"plate.png")
    Image.new("RGBA", (14, 24), (255, 192, 50, 227)).save(folder/"badge.png")
    Image.new("RGB", (40, 32), "#8335ab").save(folder/"reference.png")
    doc = dict(schema_version=1, title="Small fixture", spec=dict(width=240, height=180, fps=[25, 1],
                                                                  transition="relay"),
               expected_frames=26, overlay_scenes=["A"], budget=dict(max_encode_frames=21),
               assets=[dict(id="bg", use="render", path="plate.png"),
                       dict(id="sprite", use="render", path="badge.png"),
                       dict(id="guide", use="reference_only", path="reference.png")],
               scenes=[
                   dict(id="A", length=11, source="bg", locked=False,
                        layers=[dict(kind="image", asset="sprite", id="ball", x=108, y=13, effect="float"),
                                dict(kind="caption", id="sub", text="A line", x=35, y=129, width=170, height=34,
                                     editable_text=True, editable_y=True, font_size=18)]),
                   dict(id="B", length=13, source="bg", locked=False,
                        layers=[dict(kind="image", asset="sprite", id="same", x=80, y=9, effect="float")]),
                   dict(id="C", length=7, source="bg", locked=True)],
               effects=[dict(id="float", amplitude_px=14, editable=True)],
               transitions=[dict(id="light", left="A", right="B", overlap=5, editable=True,
                                 outgoing=dict(center=[44., 81.], velocity=[10., 0.]),
                                 incoming=dict(center=[134., 76.], velocity=[10., 0.]), speed_limit=12.)])
    data = folder/"manifest.json"
    write_json(data, doc)
    return data


@pytest.fixture(scope="session")
def m2_master(tmp_path_factory, m2_manifest):
    root = tmp_path_factory.mktemp("m2-master")/"非商品 工程"
    first = Studio.create(root, m2_manifest)
    assert first["counts"]["encoded_frames"] == 26
    return root


@pytest.fixture
def timeline(tmp_path, m2_master):
    return shutil.copytree(m2_master, tmp_path/"工程 B")


@pytest.fixture
def subtitle():
    return dict(schema_version=1, base_revision="r0001", scene_id="A", layer_id="sub", operation="move_layer_y",
                expected_y=129, requested_y=100, resolution="nearest_safe")
