"""Small real-media projects for failure injection. Never use an existing user project."""
import shutil

import pytest

from app.studio import Studio
from app.studio.examples import cup


@pytest.fixture(scope="session")
def baseline(tmp_path_factory):
    root = tmp_path_factory.mktemp("base") / "原稿 A"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cup, "SCENES", [("s01", 3), ("s02", 6), ("s03", 4)])
        Studio.demo(root)
    return root


@pytest.fixture(scope="session")
def published(baseline, tmp_path_factory):
    root = tmp_path_factory.mktemp("published") / "published"
    shutil.copytree(baseline, root)
    sdk = Studio.open(root)
    req = sdk.request("requests/raise-caption.json")
    sdk.apply(req, expect_plan=sdk.plan(req)["plan_id"])
    return root


@pytest.fixture()
def project(tmp_path, baseline):
    return shutil.copytree(baseline, tmp_path / "test copy")


@pytest.fixture()
def delivery(tmp_path, published):
    return shutil.copytree(published, tmp_path / "交付 copy")
