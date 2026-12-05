"""Repository-owned HOI4 3D pipeline support library."""

import os
import sys

# The Python command the tools print in their next-step hints: the Windows launcher, the kit's virtual environment's
# `python`, or `python3`. Usage lines in docstrings say `py -3.13`, which docs/3d-setup.md explains for macOS and Linux.
PY = "py -3.13 -B" if os.name == "nt" else ("python -B" if sys.prefix != getattr(sys, "base_prefix", sys.prefix) else "python3 -B")

# The tools write files with `newline=` (Python 3.10) and measure with numpy. An older default Python
# (3.9 on some machines) otherwise fails deep inside a tool with an unrelated error.
if sys.version_info < (3, 10):
    raise SystemExit("The 3D pipeline needs Python 3.10 or later with numpy. Run it with `py -3.13 -B <tool>` on Windows, or with Python 3.11 to 3.13 elsewhere (see docs/3d-setup.md).")
# The doctor is the first tool a new user runs: it must reach its own report with nothing installed, so it sets this flag.
try:
    if not getattr(sys, "hoi4_kit_doctor", False):
        import numpy  # noqa: F401
except ImportError:
    # The bootstrap installs the packages into the kit's own environment (`.tools/3d_pipeline/.venv`) when the host Python has
    # none. Run the tool again with that Python, once, so a new user never installs anything by hand.
    _venv_python = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".venv", "Scripts" if os.name == "nt" else "bin",
        "python.exe" if os.name == "nt" else "python",
    )
    if os.path.isfile(_venv_python) and not os.environ.get("HOI4_KIT_IN_VENV"):
        import subprocess

        raise SystemExit(subprocess.run([_venv_python, *sys.argv], env={**os.environ, "HOI4_KIT_IN_VENV": "1"}).returncode) from None
    raise SystemExit("The 3D pipeline needs numpy: install the kit's packages (`pip install --require-hashes -r .tools/3d_pipeline/requirements.lock`, see docs/3d-setup.md), then run the tool again.") from None
