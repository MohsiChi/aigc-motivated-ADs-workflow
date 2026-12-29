"""Additional invariants for the two fixture designs and CLI handoff."""

import pytest
from PIL import Image, ImageChops

from app.studio import StudioError
from app.studio.examples.citrus import mapping
from app.studio.examples.orbit import manifest
from app.studio.timeline.render import wipe
from app.studio.timeline.schema import Manifest, Relay, edit
from app.studio.timeline.timing import segments


def test_branded_transition_never_mixes_baked_headlines():
    left=Image.new("RGB",(280,460),(5,35,109))
    right=Image.new("RGB",left.size,(45,167,51))
    for data in mapping()["transitions"]:
        relay=Relay(**data)
        for i in range(relay.overlap):
            im=wipe(left,right,relay,i)
            colors={rgb for _,rgb in im.getcolors()}
            assert not {left.getpixel((0,0)),right.getpixel((0,0))} <= colors
        assert not ImageChops.difference(wipe(left,right,relay,0),left).getbbox()
        assert not ImageChops.difference(wipe(left,right,relay,relay.overlap-1),right).getbbox()


def test_secondary_engine_unrelated_to_ad():
    model=Manifest.model_validate(manifest())
    assert model.total==200 and model.spec.width>model.spec.height
    assert [p.key for p in segments(model)]==["body:launch","relay:transfer","body:drift","body:bloom"]
    assert model.scenes[0].layers[0].effect==model.scenes[1].layers[0].effect
    assert model.scenes[-1].locked
    assert not any("caption" in l.id for s in model.scenes for l in s.layers)


@pytest.mark.parametrize("value",[float("nan"),float("inf"),float("-inf")])
def test_invalid_center_is_rejected(value):
    req = dict(schema_version=1, base_revision="r0001", operation="move_anchor", transition_id="t",
               side="outgoing", expected_center=[44.,81.], center=[value,68.])
    with pytest.raises(StudioError) as exc:
        edit(req)
    assert exc.value.code=="INVALID_REQUEST"
