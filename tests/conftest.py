"""Isolate module-reload tests so sys.modules pops never leak across test files."""
import sys

import pytest


@pytest.fixture(autouse=True)
def _restore_campaign_engine_modules():
    saved = {k: v for k, v in sys.modules.items() if k == 'campaign_engine' or k.startswith('campaign_engine.')}
    try:
        yield
    finally:
        for k in list(sys.modules):
            if k == 'campaign_engine' or k.startswith('campaign_engine.'):
                sys.modules.pop(k, None)
        sys.modules.update(saved)
