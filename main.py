from __future__ import annotations

import asyncio
import logging

from bridge import run_bridge
from config import load_config


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def run() -> None:
    config = load_config()
    _configure_logging(config.verbose)
    asyncio.run(run_bridge(config))


if __name__ == "__main__":
    run()
