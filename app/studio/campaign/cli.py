"""Explicit campaign subcommands keep the legacy Studio JSON interface stable."""
from __future__ import annotations

from ..models import StudioError
from .editor import Campaign
from .schema import EDIT

COMMANDS = {
    "create": ("manifest",),
    "inspect": ("root",),
    "plan": ("root", "request"),
    "apply": ("root", "request", "expect-plan"),
    "diagnose": ("root", "source", "variant", "frame"),
    "verify": ("root",),
    "export": ("root", "destination"),
    "verify-export": ("source",),
    "branch": ("root", "destination"),
    "schema": (),
}

OPTIONAL = {
    "create": ("root", "dry-run"),
    "inspect": ("revision",),
    "verify": ("revision", "ocr-model"),
    "export": ("revision",),
    "branch": ("revision",),
    "verify-export": ("ocr-model",),
}


def dispatch(args, parser):
    help_text = dict(schema_version=1, program="python -m app.studio campaign", required=COMMANDS,
                     optional=OPTIONAL, notes=[
                         "create requires --root unless --dry-run",
                         "--request must be a JSON file path relative to --root, for example edits/move.json",
                         "schema prints the input manifest and all six edit contracts",
                         "move_caption edits detail (second shot). Missing settings.offsets entries mean 0",
                         "caption offsets are absolute pixels from the template. Negative values move upward",
                         "apply requires plan_id from plan. max_encoded_frames is an absolute limit",
                         "diagnose consumes a candidate folder with A-v.mp4 through C-s.mp4",
                         "export is self-contained. branch accepts both a bundle and a project",
                         "unchanged covers keep sha256 and origin_revision. source_revision follows the new cut",
                     ])
    if not args or "-h" in args or "--help" in args:
        return help_text
    cmd = args[0]
    if cmd not in COMMANDS:
        raise StudioError("USAGE", "未知广告工程命令", exit_code=2, commands=COMMANDS)
    for option in (*COMMANDS[cmd], *OPTIONAL.get(cmd, ())):
        if option == "dry-run":
            parser.add_argument("--dry-run", action="append_const", const=True)
        else:
            parser.add_argument("--"+option, action="append", required=option in COMMANDS[cmd],
                                type=int if option == "frame" else str)
    opts = vars(parser.parse_args(args[1:]))
    if any(v and len(v) != 1 for v in opts.values()):
        raise StudioError("USAGE", "参数不能重复", exit_code=2)
    p = {k: v[0] for k, v in opts.items() if v}
    if cmd == "schema":
        from .schema import Manifest
        return dict(schema_version=1, request=EDIT.json_schema(), manifest=Manifest.model_json_schema())
    if cmd == "verify-export":
        return Campaign.verify_export(**p)
    root = p.pop("root", None)
    if cmd == "create":
        return Campaign.create(root, **p)
    studio = Campaign(root)
    if cmd in ("plan", "apply"):
        p["request"] = studio.request(p["request"])
    return getattr(studio, cmd)(**p)
