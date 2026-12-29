"""Regression for a real yellow-on-yellow false pass at SOLI frame 68."""
from types import SimpleNamespace

import pytest
from PIL import Image

from app.studio import StudioError
from app.studio.examples.citrus import mapping
from app.studio.timeline.checks import _relay
from app.studio.timeline.render import LIGHT_RGB, paint_light
from app.studio.timeline.schema import Relay


@pytest.mark.parametrize("background", [LIGHT_RGB, (255,237,170), (11,54,63)])
def test_same_colored_background_cannot_substitute_for_the_highlight(background):
    actual = Image.new("RGB",(720,1280),background)
    t=Relay(**mapping()["transitions"][0])
    part=SimpleNamespace(start=63,relay=t,key="relay:rise")
    with pytest.raises(StudioError) as e:
        _relay(part,68,actual)
    assert e.value.code=="RELAY_JUMP" and e.value.details["frame"]==68
    paint_light(actual,t,5)
    assert _relay(part,68,actual)["error_px"]<1
