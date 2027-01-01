"""Test helpers and fixtures.

The test harness explicitly opts the existing Git monitor tests into historical
model disclosure so they exercise the same post-authorization path as a user
who passed both CLI flags.  Production defaults remain deny: this module is not
imported by the package, and ``ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS`` /
``ROUNDWEFT_ALLOW_SENSITIVE_HISTORY`` are unset outside the tests.

``tests/test_history_privacy.py`` removes these variables (or passes explicit
``False``) to verify the default-deny and sensitive-history gates themselves.
"""

import os

os.environ.setdefault("ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS", "1")
os.environ.setdefault("ROUNDWEFT_ALLOW_SENSITIVE_HISTORY", "1")
