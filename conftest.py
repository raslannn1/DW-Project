import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))

import pytest


@pytest.fixture(scope="session")
def cfg_real():
    """Real project config (points at the real data/raw cache), used only by
    the live Playwright rendering tests."""
    from src.utils import load_config, setup_logging
    cfg = load_config()
    setup_logging(cfg)
    return cfg
