"""Shared pytest configuration and fixtures.

References:
    - Doc #9 §2 (Testing Strategy)
    - Doc #6 §13 (Testing Standards)
"""

import random

import pytest


@pytest.fixture(autouse=True)
def _seed_random() -> None:
    """Pin random seeds for deterministic test execution (R-TEST-05)."""
    random.seed(0)
