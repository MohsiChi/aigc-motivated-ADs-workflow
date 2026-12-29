"""UTF-8 JSON is the only stdout protocol, including errors and usage."""
import argparse
import json
import sys

from . import Studio, StudioError

COMMANDS = {
    "doctor": [], "demo": ["root"], "inspect": ["root"], "plan": ["root", "request"],
    "apply": ["root", "request", "expect-plan"], "verify": ["root", "revision"],
    "create": ["manifest"], "import-v1": ["source"], "review": ["root"],
    "render-range": ["root", "revision", "start", "end"], "storyboard": ["root", "revision"],
    "propose-repair": ["root", "frame", "layer"], "restore": ["root", "revision"],
    "asset-list": ["root"], "asset-add": ["root", "source", "id", "use"],
}
OPTIONAL = {
    "asset-add": ["audio"],
    "create": ["root", "dry-run"], "import-v1": ["mapping", "root", "dry-run"],
    "review": ["request", "revision"], "restore": ["expect-plan"],
    "render-range": ["request", "expect-plan"], "propose-repair": ["y", "amplitude", "scope"],
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise StudioError("USAGE", message, exit_code=2, commands=COMMANDS)


def dispatch(args):
    if args and args[0] == "campaign":
        from .campaign.cli import dispatch as campaign_dispatch
        return campaign_dispatch(args[1:], Parser(prog="python -m app.studio campaign",
                                                 allow_abbrev=False, add_help=False))
    if len(args) >= 2 and args[0] == "asset" and args[1] in ("add", "list"):
        args = ["asset-"+args[1], *args[2:]]
    if "-h" in args or "--help" in args:
        return {"schema_version": 1, "program": "python -m app.studio", "required_options": COMMANDS,
                "optional_options": OPTIONAL, "campaign_help": "python -m app.studio campaign --help",
                "notes": ["create/import-v1 require --root unless --dry-run",
                                                        "restore omitting --expect-plan is a read-only plan"]}
    parser = Parser(prog="python -m app.studio", allow_abbrev=False, add_help=False)
    sub = parser.add_subparsers(dest="command", required=True)
    for command, options in COMMANDS.items():
        child = sub.add_parser(command, allow_abbrev=False, add_help=False)
        for option in options+OPTIONAL.get(command, []):
            if option == "dry-run":
                child.add_argument("--"+option, action="append_const", const=True)
            else:
                field = int if option in ("frame", "start", "end", "y", "amplitude") else str
                child.add_argument("--"+option, required=option in options, action="append", type=field)
    params = vars(parser.parse_args(args))
    name = params.pop("command")
    if any(v and len(v) != 1 for v in params.values()):
        parser.error("选项只能出现一次")
    p = {k: v[0] for k, v in params.items() if v}
    if name == "doctor":
        return Studio.doctor()
    root = p.get("root")
    if name in ("create", "import-v1"):
        dry = p.get("dry_run", False)
        if not dry and root is None:
            parser.error("请指定 --root 或 --dry-run")
        if name == "create":
            return Studio.create(root, p["manifest"], dry_run=dry)
        return Studio.import_v1(root, p["source"], mapping=p.get("mapping"), dry_run=dry)
    if name == "demo":
        return Studio.demo(root)
    studio = Studio.open(root)
    if name == "inspect":
        return studio.inspect()
    if name == "verify":
        return studio.verify(p["revision"])
    if name in ("apply", "plan"):
        request = studio.request(p["request"])
        return studio.plan(request) if name == "plan" else studio.apply(request, expect_plan=p["expect_plan"])
    if not hasattr(studio, "render_range"):
        raise StudioError("UNSUPPORTED_OPERATION", "该命令需要 M2 时间轴工程", exit_code=2, command=name)
    if name == "storyboard":
        return studio.storyboard(p["revision"])
    if name == "render-range":
        request = studio.request(p["request"]) if "request" in p else None
        return studio.render_range(p["revision"], p["start"], p["end"],
                                   request=request, expect_plan=p.get("expect_plan"))
    if name == "restore":
        return (studio.restore(p["revision"], expect_plan=p["expect_plan"]) if "expect_plan" in p
                else studio.plan_restore(p["revision"]))
    if name == "propose-repair":
        return studio.propose_repair(p["frame"], p["layer"], requested_y=p.get("y"),
                                     amplitude_px=p.get("amplitude"), scope=p.get("scope", "local"))
    if name == "review":
        from .project import Repository, read_json
        request = read_json(Repository(root).path(p["request"]), request=True) if "request" in p else None
        return studio.review(request, revision=p.get("revision"))
    if name == "asset-list":
        return studio.asset_list()
    if name == "asset-add":
        return studio.asset_add(p["source"], p["id"], use=p["use"], audio=p.get("audio", "reject"))
    parser.error("未知命令")


def main():
    code = 0
    try:
        result = dispatch(sys.argv[1:])
    except StudioError as exc:
        result, code = exc.as_dict(), exc.exit_code
    except KeyboardInterrupt:
        result, code = StudioError("INTERRUPTED", "执行已中断", exit_code=4).as_dict(), 4
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        result = StudioError("EXECUTION_ERROR", "执行失败，详见标准错误", exit_code=4,
                             error_type=type(exc).__name__).as_dict()
        code = 4
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, allow_nan=False)+"\n").encode("utf-8"))
    return code


if __name__ == "__main__":
    sys.exit(main())
