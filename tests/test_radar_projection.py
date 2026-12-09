"""Checks Treasure Radar's world-to-screen math. Run: python tests/test_radar_projection.py"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

for mod in ("unrealsdk", "unrealsdk.hooks", "unrealsdk.unreal", "mods_base", "ui_utils"):
    sys.modules[mod] = MagicMock()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from treasure_radar import project  # noqa: E402

W, H, FOV = 1920, 1080, 90
cam = (0, 0, 0)


def near(a, b):
    return abs(a - b) < 0.5


# Looking along +X (yaw 0): straight ahead is the centre; +Y is right; +Z is up.
assert project(cam, 0, 0, FOV, W, H, (1000, 0, 0)) == (W / 2, H / 2)
x, y = project(cam, 0, 0, FOV, W, H, (1000, 1000, 0))  # 45 deg right = edge of a 90 deg view
assert near(x, W) and near(y, H / 2), (x, y)
x, y = project(cam, 0, 0, FOV, W, H, (1000, 0, 200))
assert near(x, W / 2) and y < H / 2, (x, y)
assert project(cam, 0, 0, FOV, W, H, (-1000, 0, 0)) is None  # behind
# Turned to face +Y (yaw a quarter turn): that point is now dead centre.
x, y = project(cam, 0, 16384, FOV, W, H, (0, 1000, 0))
assert near(x, W / 2) and near(y, H / 2), (x, y)
# Looking down (pitch negative wraps to 65536 - n in Unreal): a point below is centred.
x, y = project(cam, 65536 - 16384 // 2, 0, FOV, W, H, (1000, 0, -1000))
assert near(x, W / 2) and near(y, H / 2), (x, y)
print("ok: projection")
