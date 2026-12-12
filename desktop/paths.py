"""Where TallyBeam keeps its library, cache and logs. Standard library only.

Keep in step with Product.DataRoot in packaging/Common.cs.
"""

from pathlib import Path
import os


def data_root():
    chosen = os.environ.get("TALLYBEAM_DATA_DIR")
    if chosen:
        return Path(chosen)
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
    # Profile created before the TallyBeam name: keep using it, never move user data.
    old = local / "OmerMetrajData"
    return old if old.is_dir() else local / "TallyBeam"
