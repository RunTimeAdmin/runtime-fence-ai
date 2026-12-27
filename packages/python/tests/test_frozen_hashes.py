import pathlib
import subprocess
import sys

from runtime_fence._frozen_hashes import FROZEN_HASHES

PACKAGE = pathlib.Path(__file__).parent.parent


def test_frozen_hashes_are_current():
    """If this fails: python freeze_hashes.py > runtime_fence/_frozen_hashes.py"""
    out = subprocess.run(
        [sys.executable, str(PACKAGE / "freeze_hashes.py")],
        capture_output=True, text=True, check=True,
    ).stdout
    live = {}
    exec(out, live)
    assert live["FROZEN_HASHES"] == FROZEN_HASHES
    assert "policy_loader.py" in FROZEN_HASHES
