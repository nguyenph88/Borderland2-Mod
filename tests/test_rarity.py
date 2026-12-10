"""Checks Auto Pickup's rarity-from-name rule outside the game (the SDK modules are stubbed).

Run: python tests/test_rarity.py
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

for mod in ("unrealsdk", "unrealsdk.hooks", "mods_base"):
    sys.modules[mod] = MagicMock()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auto_pickup import UNIQUE, rank_from_name  # noqa: E402

CASES = {
    "AR_Bandit": 0,  # seen in game: no rarity word = common
    "Pistol_Jakobs": 0,
    "Pistol_Dahl_2_Uncommon": 1,  # seen in game
    "ItemGrade_Gear_Shield_Standard_01_Common": 0,  # seen in game
    "Pistol_Jakobs_3_Rare": 2,
    "SG_Torgue_4_VeryRare": 3,
    "AR_Dahl_5_Alien": 3,  # E-tech
    "ItemGrade_Gear_Shield_Absorption_06_Legendary": 4,
    "Pistol_Maliwan_5_ThunderballFists": UNIQUE,  # named unique: always kept
    "GM_AreaEffect_1_NoInterp": 0,  # seen in game: common grenade, was wrongly "unique"
    "GM_Singularity_1_NoInterp": 0,  # seen in game
    "GM_Transfusion_2_Uncommon_NoInterp": 1,  # seen in game
    "": UNIQUE,  # unreadable: kept rather than lost
}

for name, expected in CASES.items():
    got = rank_from_name(name)
    assert got == expected, f"{name!r}: expected {expected}, got {got}"
print(f"ok: {len(CASES)} names")
