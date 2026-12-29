"""Compose only changed clips. The verifier never calls this module."""
from __future__ import annotations

from contextlib import closing
from time import monotonic

from PIL import Image

from .media import Media
from .models import Clip, Project, Revision, Scene, digest, require
from .planner import node_keys
from .project import Repository


def compose(base, layer, card):
    base.paste(card, (layer.x, layer.y))
    return base


class Render:
    def __init__(self, repo: Repository, media: Media, stage):
        self.repo, self.media, self.stage = repo, media, stage
        self.counts = dict(plate_calls=0, plate_frames=0, composed_frames=0, encode_calls=0,
                           encoded_frames=0, reused_clips=0, reused_frames=0, mux_calls=0,
                           provider_calls=0, external_cost_usd=0)
        self.nodes = []

    def image(self, image, kind, origin):
        output = self.stage.parent / f"{kind}.png"
        image.save(output)
        return self.repo.put(output, kind, origin)

    def plate(self, scene_id, spec, frames, source):
        start = monotonic()
        output = self.stage.parent / "plate.mkv"
        self.counts["plate_calls"] += 1
        inputs = self.media.encode(output, frames, spec, plate=True)
        self.counts["plate_frames"] += len(inputs)
        asset = self.repo.put(output, "plate", source)
        self.nodes.append(dict(node=f"plate:{scene_id}", action="built", frames=len(inputs),
                               input_sha256=digest(inputs), output=asset.path,
                               seconds=round(monotonic()-start, 4)))
        return asset

    def _frames(self, scene, spec):
        layer = scene.layers[0] if scene.layers else None
        if layer:
            with Image.open(self.repo.path(layer.card.path)) as source:
                card = source.convert("RGB")
        with closing(self.media.rgb(self.repo.path(scene.plate.path), spec)) as source:
            for image in source:
                if layer:
                    image = compose(image, layer, card)
                    self.counts["composed_frames"] += 1
                yield image

    def _encode(self, project: Project, scene: Scene):
        start = monotonic()
        output = self.stage.parent / "clip.mp4"
        keys = node_keys(scene, project, self.media.versions)
        self.counts["encode_calls"] += 1
        with closing(self._frames(scene, project.spec)) as frames:
            inputs = self.media.encode(output, frames, project.spec)
        self.counts["encoded_frames"] += len(inputs)
        require(len(inputs) == scene.length, "合成输入缺帧", code="FRAME_COUNT", scene_id=scene.id,
                expected=scene.length, actual=len(inputs))
        asset = self.repo.put(output, "clip", f"encode:{scene.id}")
        self.nodes.append(dict(node=f"compose:{scene.id}", action="built", key=keys["compose"],
                               output_rgb_sha256=digest(inputs), frames=len(inputs)))
        self.nodes.append(dict(node=f"encode:{scene.id}", action="built", key=keys["encode"],
                               output=asset.path, frames=len(inputs), seconds=round(monotonic()-start, 4)))
        return Clip(file=asset, input_rgb_sha256=inputs, node_key=keys["encode"])

    def render(self, project: Project, *, previous: Revision | None = None, plan=None) -> Revision:
        clips = {}
        for scene in project.scenes:
            if previous:
                self.nodes.append(dict(node=f"plate:{scene.id}", action="reused",
                                       source=previous.revision, output=scene.plate.path))
            for layer in scene.layers:
                self.nodes.append(dict(node=f"card:{scene.id}:{layer.id}", output=layer.card.path,
                                       action="reused" if previous else "built"))
            if previous and f"encode:{scene.id}" not in plan["compute_scope"]["recompute"]:
                clip = previous.clips[scene.id]
                clips[scene.id] = clip
                self.counts["reused_clips"] += 1
                self.counts["reused_frames"] += scene.length
                self.nodes.append(dict(node=f"compose:{scene.id}", action="reused",
                                       source=previous.revision, output_rgb_sha256=digest(clip.input_rgb_sha256)))
                self.nodes.append(dict(node=f"encode:{scene.id}", action="reused", key=clip.node_key,
                                       source=previous.revision, output=clip.file.path, frames=scene.length))
            else:
                clips[scene.id] = self._encode(project, scene)
        ordered = [clips[s.id].file for s in project.scenes]
        start = monotonic()
        self.counts["mux_calls"] += 1
        self.media.join([self.repo.path(a.path) for a in ordered], self.stage / "final.mp4", project.spec)
        self.nodes.append(dict(node="mux", action="stream_copy", inputs=[a.sha256 for a in ordered],
                               output="final.mp4", seconds=round(monotonic()-start, 4)))
        number = int(previous.revision[1:])+1 if previous else 1
        return Revision(schema_version=1, revision=f"r{number:04d}",
                        parent=previous.revision if previous else None, creative=project, clips=clips)
