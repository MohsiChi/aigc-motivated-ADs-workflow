"""Freeze the study inputs and budgets before running either operator."""
import argparse
import random
from datetime import datetime, timezone
from pathlib import Path

from app.studio.project import check_file, read_json, sha, write_json
from .trial import GROUPS, LIMITS, ORDERS


def freeze(root):
    if (root/"records").exists() or (root/"arms").exists():
        raise ValueError("Registration must precede assignment")
    groups = list(GROUPS)
    random.SystemRandom().shuffle(groups)
    files = [root/"protocol.json", *sorted(Path("scripts/m3_lab").glob("*.py")),
             *sorted(Path("app/studio/campaign").glob("*.py")), Path("scripts/m3_lab/protocol.md"),
             Path("app/studio/campaign/review.html")]
    for item in ORDERS:
        kit = root/"inputs"/item
        fingerprint = kit/"fingerprints.json"
        if sha(fingerprint) != read_json(root/"reference"/item/"reference.json")["source"]:
            raise ValueError(item)
        for filename, expected in read_json(fingerprint)["files"].items():
            check_file(kit, filename, expected)
        files.extend([fingerprint, root/"reference"/item/"reference.json", root/"truth"/item/"events.json"])
    write_json(root/"registration.json", dict(schema_version=1,
               start=datetime.now(timezone.utc).isoformat(), arm_order=groups,
               agent_mode="new-session-per-arm, serial; same inherited model",
               primary="median elapsed receipt to acceptance over 12 edits per arm, including retries and independent judge",
               budget_seconds=LIMITS, cost=0, provenance={str(p): sha(p) for p in files}))
    return groups


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--root", type=Path, required=True)
    print(freeze(cli.parse_args().root))
