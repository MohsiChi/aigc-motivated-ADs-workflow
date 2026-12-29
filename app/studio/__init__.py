"""Agent Video Studio — local, verified video revisions."""
from .models import MoveRequest, StudioError
from .service import Studio

__all__ = ["MoveRequest", "Studio", "StudioError", "Campaign", "BrandKit", "ProductFacts"]


def __getattr__(name):
    if name in {"Campaign", "BrandKit", "ProductFacts"}:
        from . import campaign
        return getattr(campaign, name)
    raise AttributeError(name)
