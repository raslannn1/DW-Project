"""One command runs everything:   python -m src.pipeline
Offline re-run from saved raw data: python -m src.pipeline --offline
Single stage (from saved interim):  python -m src.pipeline --stage clean --stage dates
Stages always run in pipeline order (dates before parse before clean), whatever the order you pass."""
from __future__ import annotations

import argparse
import logging
import sys

from . import (clean, dates, figures, ingest, integrate, profile, publish, text, transform,
               validate)
from .utils import STAGE_ORDER, load_config, setup_logging, verify_manifest

log = logging.getLogger("pipeline")
STAGES = {"ingest": ingest.run, "parse": text.run, "profile": profile.run, "clean": clean.run,
          "dates": dates.run, "transform": transform.run, "integrate": integrate.run,
          "validate": validate.run, "figures": figures.run, "publish": publish.run}


def run_stages(cfg: dict, stages: list[str], offline: bool) -> None:
    for name in STAGE_ORDER:
        if name in stages:
            log.info("=== stage: %s ===", name)
            STAGES[name](cfg, offline)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--offline", action="store_true", help="never touch the network; use raw files + cache")
    ap.add_argument("--stage", action="append", choices=STAGE_ORDER, help="run only these stages")
    ap.add_argument("--verify", action="store_true", help="only re-hash raw files against MANIFEST.csv")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    setup_logging(cfg)
    if a.verify or a.offline:
        res = verify_manifest(cfg)
        bad = [r for r in res if r[1] != "OK"]
        log.info("manifest check: %d files, %d problems", len(res), len(bad))
        if bad:
            log.error("raw files differ from manifest: %s", bad)
            return 2
        if a.verify:
            return 0
    try:
        run_stages(cfg, a.stage or STAGE_ORDER, a.offline)
    except Exception:
        log.exception("pipeline failed")
        return 1
    log.info("pipeline finished")
    return 0


if __name__ == "__main__":
    sys.exit(main())
