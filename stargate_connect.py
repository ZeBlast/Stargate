"""Stargate Connect was folded into the one Stargate app (stargate_app.py).

This file stays so that a "start at sign-in" entry made by an older version
keeps working: it opens the Stargate app, which shows the member screens on a
linked computer. Turning "Start Stargate when I sign in" off and on again in
the app replaces the old entry with the new one.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from stargate_app import main  # noqa: E402

if __name__ == "__main__":
    main()
