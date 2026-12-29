"""Offline media I/O. All subprocesses are bounded and use argv, never the shell."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageFont, __version__ as pillow_version

from .models import Spec, StudioError, require

TIMEOUT = 180
LOG_LIMIT = 2000
OPTIONS = ["-v", "error", "-nostdin", "-xerror"]


def _command(args, timeout=TIMEOUT) -> bytes:
    try:
        run = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise StudioError("TIMEOUT", "媒体命令超时", exit_code=4, retryable=True,
                          tool=Path(args[0]).name, seconds=timeout) from exc
    if run.returncode:
        raise StudioError("MEDIA_ERROR", "媒体工具执行失败", exit_code=4, tool=Path(args[0]).name,
                          returncode=run.returncode, log=run.stderr[-LOG_LIMIT:].decode("utf8", "replace"))
    return run.stdout


@contextmanager
def _pipe(args, *, write=False):
    """One streaming pipe. Drain diagnostics concurrently and kill even if a read/write blocks."""
    proc = subprocess.Popen(args, stdin=subprocess.PIPE if write else subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL if write else subprocess.PIPE, stderr=subprocess.PIPE)
    tail = bytearray()
    expired = threading.Event()

    def drain():
        while chunk := proc.stderr.read(4096):
            tail.extend(chunk)
            del tail[:-LOG_LIMIT]

    def abort():
        expired.set()
        proc.kill()

    reader = threading.Thread(target=drain, daemon=True)
    timer = threading.Timer(TIMEOUT, abort)
    reader.start()
    timer.start()
    stream = proc.stdin if write else proc.stdout
    try:
        try:
            with stream:
                yield stream
        except BrokenPipeError:
            pass  # ffmpeg's exit code and stderr below explain the broken pipe.
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        timer.cancel()
        reader.join()
        proc.stderr.close()
        if expired.is_set():
            raise StudioError("TIMEOUT", "媒体流超时", exit_code=4, retryable=True, seconds=TIMEOUT)
    if proc.returncode:
        raise StudioError("MEDIA_ERROR", "媒体流处理失败", exit_code=4,
                          returncode=proc.returncode, log=tail.decode("utf-8", "replace"))


def _find(name):
    env = "STUDIO_" + name.upper()
    override = os.environ.get(env)
    result = shutil.which(override or name)
    if not result and name == "ffmpeg" and not override:
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            result = shutil.which(get_ffmpeg_exe())
        except (RuntimeError, ImportError):
            pass
    if not result:
        raise StudioError("MISSING_TOOL", f"缺少 {name}，请安装完整 FFmpeg 或配置 {env}",
                          exit_code=2, missing=name, variable=env)
    return result


@dataclass(frozen=True)
class Media:
    ffmpeg: str
    ffprobe: str
    versions: dict

    @classmethod
    def discover(cls):
        ffmpeg, ffprobe = _find("ffmpeg"), _find("ffprobe")
        versions = {"pillow": pillow_version, "python": platform.python_version()}
        for key, exe in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)):
            try:
                info = _command([exe, "-version"], timeout=10)
                if not info.startswith((key + " version ").encode()):
                    raise ValueError("unexpected version banner")
                versions[key] = info.splitlines()[0].decode("utf8", "replace")
                versions[key + "_build"] = hashlib.sha256(info).hexdigest()
            except (ValueError, StudioError, OSError) as exc:
                raise StudioError("BAD_TOOL", f"无法确认 {key} 版本，请检查 STUDIO_{key.upper()}",
                                  exit_code=2, tool=key) from exc
        return cls(ffmpeg, ffprobe, versions)

    def encode(self, path: Path, frames, spec: Spec, *, plate=False) -> list[str]:
        """Hash the exact RGB bytes sent to the encoder, before any subsampling."""
        args = [self.ffmpeg, *OPTIONS, "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
                "-s", f"{spec.width}x{spec.height}", "-r", spec.rate, "-i", "pipe:0", "-an"]
        if plate:
            args += ["-vf", "setsar=1", "-c:v", "libx264rgb", "-preset", "ultrafast",
                     "-crf", "0", "-pix_fmt", "rgb24"]
        else:
            args += ["-vf", "setsar=1,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
                     "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
                     "-color_trc", "bt709", "-video_track_timescale", str(spec.fps[0] * 512),
                     "-movflags", "+faststart"]
        args += ["-threads", "4", "-bf", "0", "-g", "50", "-flags", "+cgop",
                 "-x264-params", "open-gop=0:scenecut=0", str(path)]
        hashes = []
        with _pipe(args, write=True) as stream:
            for image in frames:
                require(image.mode == "RGB" and image.size == spec.size, "渲染帧规格错误",
                        code="BAD_FRAME", frame=len(hashes))
                raw = image.tobytes()
                stream.write(raw)
                hashes.append(hashlib.sha256(raw).hexdigest())
        return hashes

    def rgb(self, path: Path, spec: Spec):
        args = [self.ffmpeg, *OPTIONS, "-threads", "4", "-i", str(path), "-map", "0:v:0",
                "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        size = spec.width * spec.height * 3
        with _pipe(args) as stream:
            while data := stream.read(size):
                require(len(data) == size, "解码帧不完整", code="BAD_FRAME", file=path.name)
                yield Image.frombytes("RGB", spec.size, data)

    def join(self, clips: list[Path], final: Path, spec: Spec):
        # Only repository-generated relative asset names enter the concat manifest.
        listing = final.with_suffix(".ffconcat")
        names = [Path(os.path.relpath(p, listing.parent)).as_posix() for p in clips]
        listing.write_text("".join(f"file '{name}'\n" for name in names), encoding="ascii")
        try:
            _command([self.ffmpeg, *OPTIONS, "-n", "-f", "concat", "-safe", "0",
                      "-protocol_whitelist", "file", "-i", str(listing),
                      "-map", "0:v:0", "-c:v", "copy", "-an", "-movflags", "+faststart",
                      "-video_track_timescale", str(spec.fps[0] * 512), str(final)])
        finally:
            listing.unlink(missing_ok=True)

    def probe(self, path: Path, spec: Spec, length: int, *, starts=(0,)) -> dict:
        label = f"{path.parent.name}/{path.name}"
        data = json.loads(_command([self.ffprobe, "-v", "error", "-show_streams", "-show_frames",
                                   "-show_entries", "frame=pts,duration,pkt_duration,key_frame,pict_type",
                                   "-of", "json", str(path)]))
        streams, frames = data.get("streams", []), data.get("frames", [])
        require(len(streams) == 1, "必须只有一条视频流", code="STREAM_SPEC", file=label,
                stream_count=len(streams))
        stream = streams[0]
        expected = dict(codec_type="video", codec_name=spec.codec, pix_fmt=spec.pixel_format,
                        width=spec.width, height=spec.height, sample_aspect_ratio=spec.sar,
                        has_b_frames=0, color_space="bt709")
        for name, value in expected.items():
            require(stream.get(name) == value, "视频流规格不符", code="STREAM_SPEC",
                    file=label, field=name, expected=value, actual=stream.get(name))
        require(len(frames) == length, "实测帧数不符", code="FRAME_COUNT", file=label,
                expected=length, actual=len(frames))
        try:
            timebase = Fraction(stream["time_base"])
            average = Fraction(stream["avg_frame_rate"])
            nominal = Fraction(stream["r_frame_rate"])
        except (ValueError, ZeroDivisionError, KeyError, TypeError) as exc:
            raise StudioError("STREAM_TIMING", "探测到无效帧率或时间基", exit_code=4, file=label) from exc
        rate = Fraction(*spec.fps)
        require(timebase == Fraction(1, spec.fps[0] * 512) and average == nominal == rate,
                "帧率或时间基不符", code="STREAM_TIMING", file=label,
                fps=stream["avg_frame_rate"], time_base=str(timebase))
        pts = []
        for i, frame in enumerate(frames):
            stamp = frame.get("pts")
            duration = frame.get("duration", frame.get("pkt_duration"))
            require(type(stamp) is int and stamp * timebase == i / rate and
                    (duration is None or type(duration) is int and duration * timebase == 1 / rate),
                    "显示时间戳不连续", code="BAD_TIMESTAMP", file=label, frame=i,
                    expected=str(i / rate), pts=stamp, time_base=str(timebase), duration=duration)
            if i in starts:
                require(frame.get("key_frame") == 1 and frame["pict_type"] == "I",
                        "切点不是独立关键帧", code="BAD_CUT", file=label, frame=i)
            pts.append(stamp)
        require(type(stream.get("duration_ts")) is int and stream["duration_ts"] * timebase == length / rate,
                "实测流时长不符", code="STREAM_TIMING", file=label)
        return dict(width=stream["width"], height=stream["height"], fps=stream["avg_frame_rate"],
                    codec=stream["codec_name"], pixel_format=stream["pix_fmt"],
                    sar=stream["sample_aspect_ratio"], audio_streams=0, frames=len(frames),
                    time_base=str(timebase), timestamps_checked=len(pts), first_pts=pts[0], last_pts=pts[-1],
                    duration_seconds=float(stream["duration_ts"] * timebase),
                    keyframe_starts=list(starts), pts=pts)

    def frame_hashes(self, path: Path, length: int) -> list[str]:
        """FFmpeg's framehash muxer receives decoded planar YUV bytes in display order."""
        data = _command([self.ffmpeg, *OPTIONS, "-threads", "4", "-i", str(path),
                         "-map", "0:v:0", "-fps_mode", "passthrough", "-pix_fmt", "yuv420p",
                         "-c:v", "rawvideo", "-f", "framehash", "-hash", "sha256", "pipe:1"])
        rows = [row.rsplit(",", 1)[-1].strip() for row in data.decode("ascii").splitlines()
                if row and not row.startswith("#")]
        require(len(rows) == length and all(len(h) == 64 for h in rows),
                "解码摘要缺帧", code="FRAME_COUNT", file=path.name, expected=length, actual=len(rows))
        return rows


def doctor():
    tools = Media.discover()
    spec = Spec(width=48, height=64, fps=[25, 1])
    try:
        font = ImageFont.load_default(size=18)
        font_digest = hashlib.sha256(font.font_bytes).hexdigest()
        with tempfile.TemporaryDirectory(prefix="studio-doctor-") as tmp:
            clip, plate = Path(tmp) / "probe.mp4", Path(tmp) / "source.mkv"
            frames = [Image.new("RGB", spec.size, shade) for shade in ("#17547e", "#a0ef61")]
            original = tools.encode(plate, frames, spec, plate=True)
            replayed = tools.encode(clip, tools.rgb(plate, spec), spec)
            require(original == replayed, "RGB 底片无法无损还原")
            report = tools.probe(clip, spec, len(frames))
            tools.frame_hashes(clip, len(frames))
    except (StudioError, OSError, TypeError, AttributeError) as exc:
        raise StudioError("CAPABILITY_MISSING", "需要带 FreeType 的 Pillow ≥10.1 和完整 FFmpeg / FFprobe",
                          exit_code=2, cause=exc.as_dict() if isinstance(exc, StudioError) else str(exc),
                          required=["libx264", "libx264rgb", "H.264 decoder", "framehash", "ffprobe"]) from exc
    return dict(schema_version=1, status="ready", tools=tools.versions, renderer="Pillow RGB",
                font_sha256=font_digest, lossless_rgb=True, encoder="libx264", plate_encoder="libx264rgb",
                decoded=report["frames"], timestamps_checked=report["timestamps_checked"], missing=[])
