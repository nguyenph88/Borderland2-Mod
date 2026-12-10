"""Checks Hit Aura's aim math. Run: python tests/test_aura_aim.py"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

for mod in ("unrealsdk", "unrealsdk.hooks", "unrealsdk.unreal", "mods_base", "ui_utils"):
    sys.modules[mod] = MagicMock()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hit_aura import aim_rotation  # noqa: E402

# Unreal: X forward, Y right, Z up; a quarter turn is 16384.
assert aim_rotation((0, 0, 0), (1000, 0, 0)) == (0, 0)
assert aim_rotation((0, 0, 0), (0, 1000, 0)) == (0, 16384)
assert aim_rotation((0, 0, 0), (-1000, 0, 0)) == (0, 32768)
assert aim_rotation((0, 0, 0), (1000, 0, 1000)) == (8192, 0)  # 45 deg up
assert aim_rotation((100, 100, 100), (100, 100, 0)) == (-16384, 0)  # straight down
print("ok: aura aim")
