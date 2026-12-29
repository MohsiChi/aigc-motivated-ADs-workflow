"""Post-trial component benchmark. No published result or agent time is substituted."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from statistics import median
from time import perf_counter

from app.studio.campaign.render import check_movies
from app.studio.campaign.repository import CampaignRepository
from app.studio.media import Media
from app.studio.models import digest
from app.studio.project import write_json


def compare(root, out):
    repo = CampaignRepository(root)
    snap = repo.load()
    media = Media.discover()
    workers = max(1, min(3, (os.cpu_count() or 1)//4))
    rows = []
    sequence = [(1, workers), (workers, 1), (workers, 1), (1, workers)]
    for batch, order in enumerate(sequence, 1):
        for jobs in order:
            start = perf_counter()
            checked = check_movies(media, snap.directory, snap.doc, snap.frames, workers=jobs)
            row = dict(pair=batch, workers=jobs, elapsed_s=perf_counter()-start,
                       decoded=sum(len(r[0]) for r in checked.values()), signature=digest(checked))
            rows.append(row)
            print(batch, jobs, round(row["elapsed_s"], 3), row["decoded"], flush=True)
    assert len({r["signature"] for r in rows}) == 1
    def p50(n):
        return median(r["elapsed_s"] for r in rows if r["workers"] == n)

    write_json(out, dict(schema_version=1, subject="verify six final movies, not end-to-end editing",
                         base_receipt=snap.receipt_hash, serial_p50_s=p50(1), concurrent_p50_s=p50(workers),
                         saving=1-p50(workers)/p50(1), jobs=workers, runs=rows, tools=media.versions))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    compare(args.root, args.out)
