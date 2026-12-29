"""No media is generated here. Test the JSON, path and failure contracts."""
import json
import os
import subprocess
import sys

import pytest

from app.studio import Studio, StudioError
from app.studio import media
from app.studio.__main__ import dispatch
from app.studio.models import Spec
from app.studio.project import Repository


def command(*args):
    return subprocess.run([sys.executable, "-X", "utf8", "-m", "app.studio", *map(str, args)],
                          capture_output=True, timeout=30)


@pytest.mark.parametrize("args", [
    [], ["apply"], ["plan", "--root", "x", "--request", "a", "--request", "b"],
    ["inspect", "--roo", "x"], ["review"], ["verify", "--root", "x", "--revision", "../1"],
])
def test_argument_errors_are_structured(args):
    with pytest.raises(StudioError) as e:
        dispatch(args)
    assert e.value.exit_code == 2
    assert e.value.code in {"USAGE", "INVALID_REVISION"}


def test_cli_errors_are_single_utf8_json_and_do_not_import_v1(tmp_path):
    result = command("plan", "--root", tmp_path, "--request", "没有这个文件.json")
    assert result.returncode == 2
    error = json.loads(result.stdout.decode("utf-8"))
    assert error["schema_version"] == 1 and error["code"] == "INVALID_REQUEST"
    assert "没有这个文件" in error["details"]["file"]
    assert result.stderr == b"" and len(result.stdout.splitlines()) == 1
    run = subprocess.run([sys.executable, "-c",
                          "import app.studio, sys; assert not {'app.config','fastapi','dotenv','openai'}"
                          ".intersection(sys.modules)"], capture_output=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("tool", ["ffmpeg", "ffprobe"])
def test_missing_capability_fails_doctor(tmp_path, monkeypatch, tool):
    monkeypatch.setenv(f"STUDIO_{tool.upper()}", str(tmp_path/"absent"))
    result = command("doctor")
    assert result.returncode == 2
    problem = json.loads(result.stdout)
    assert problem["code"] == "MISSING_TOOL" and problem["details"]["missing"] == tool
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("raw", [
    "../outside.json", "./a", "requests/../a", r"requests\..\..\outside.json",
    "/absolute", "//unc/share/f", "D:/escape", "c:file", r"\escape", "name:stream",
    "inner/.. /file", "inner//f", "CONIN$", "requests/NUL.json", "", "file\0name", "foo\nbar",
])
def test_request_paths_never_leave_root(tmp_path, raw):
    with pytest.raises(StudioError) as raised:
        Studio.open(tmp_path).request(raw)
    assert raised.value.code == "UNSAFE_PATH" and not any(tmp_path.iterdir())


def test_request_cannot_follow_link(tmp_path):
    inside, outside = tmp_path/"project", tmp_path/"elsewhere"
    inside.mkdir()
    outside.mkdir()
    (outside/"proof.json").write_text("{}", encoding="utf-8")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(inside/"requests"))
    else:
        (inside/"requests").symlink_to(outside, target_is_directory=True)
    with pytest.raises(StudioError) as raised:
        Studio.open(inside).request("requests/proof.json")
    assert raised.value.code == "UNSAFE_PATH"


@pytest.mark.parametrize("raw", [b"null", b"[]", b"{", b"\xff", b'{"a":0,"a":1}', b" "*65537],
                         ids=["null", "array", "incomplete", "encoding", "duplicate", "too_large"])
def test_bad_json_is_rejected(tmp_path, raw):
    (tmp_path/"req.json").write_bytes(raw)
    with pytest.raises(StudioError) as e:
        Studio.open(tmp_path).request("req.json")
    assert e.value.code == "INVALID_REQUEST"


def test_newer_format_never_migrated_implicitly(tmp_path):
    head = tmp_path/"HEAD"
    head.write_text('{"schema_version":99}', encoding="utf-8")
    with pytest.raises(StudioError) as e:
        Studio.open(tmp_path).inspect()
    assert e.value.code == "UNSUPPORTED_SCHEMA"
    assert head.read_text("utf8") == '{"schema_version":99}'


def test_kernel_lock_conflict_and_release(tmp_path):
    repo = Repository(tmp_path)
    with repo.writer(initialize=True):
        (tmp_path/"HEAD").write_text("{}", encoding="utf-8")
        with pytest.raises(StudioError) as raised, repo.writer():
            pytest.fail("held lock acquired twice")
        assert raised.value.retryable and raised.value.code == "WRITER_BUSY"
    with repo.writer():
        assert (tmp_path/".studio.lock").stat().st_size == 0


def test_stream_timeout_kills_blocked_reader(monkeypatch):
    monkeypatch.setattr(media, "TIMEOUT", .3)
    with pytest.raises(StudioError) as err:
        with media._pipe([sys.executable, "-c", "import time; time.sleep(30)"]) as pipe:
            pipe.read(1)
    assert err.value.code == "TIMEOUT" and err.value.retryable


def test_failed_process_returns_bounded_diagnostics():
    with pytest.raises(StudioError) as err:
        with media._pipe([sys.executable, "-c",
                          "import sys;sys.stderr.write('X'*100000+'end');sys.exit(7)"]) as pipe:
            pipe.read()
    assert err.value.code == "MEDIA_ERROR" and err.value.details["returncode"] == 7
    log = err.value.details["log"]
    assert len(log) == media.LOG_LIMIT and log.endswith("end")


@pytest.mark.parametrize("fault,code", [
    ("pts", "BAD_TIMESTAMP"), ("duration", "BAD_TIMESTAMP"), ("time_base", "STREAM_TIMING"),
    ("key", "BAD_CUT"), ("audio", "STREAM_SPEC"), ("b_frames", "STREAM_SPEC"),
    ("sar", "STREAM_SPEC"), ("format", "STREAM_SPEC"), ("rate", "STREAM_TIMING"),
])
def test_malformed_probe_data_is_not_accepted(monkeypatch, tmp_path, fault, code):
    stream = dict(codec_type="video", codec_name="h264", pix_fmt="yuv420p", width=80, height=100,
                  sample_aspect_ratio="1:1", has_b_frames=0, color_space="bt709", time_base="1/12800",
                  r_frame_rate="25/1", avg_frame_rate="25/1", duration_ts=1536)
    frames = [dict(pts=512*i, duration=512, key_frame=1, pict_type="I") for i in range(3)]
    data = dict(streams=[stream], frames=frames)
    if fault == "audio":
        data["streams"].append({"codec_type": "audio"})
    elif fault == "key":
        frames[2]["key_frame"] = 0
    elif fault in ("pts", "duration"):
        frames[1][fault] += 1
    else:
        key, value = {"time_base": ("time_base", "1/200"), "b_frames": ("has_b_frames", 1),
                      "sar": ("sample_aspect_ratio", "5:4"), "format": ("pix_fmt", "yuv444p"),
                      "rate": ("avg_frame_rate", "0/0")}[fault]
        stream[key] = value
    monkeypatch.setattr(media, "_command", lambda args: json.dumps(data).encode())
    with pytest.raises(StudioError) as err:
        media.Media("", "", {}).probe(tmp_path/"clip.mp4", Spec(width=80, height=100, fps=[25, 1]),
                                       3, starts=[0, 2])
    assert err.value.code == code
