"""Checks the 'treasure chest or junk container?' rule, and that Auto Pickup and Treasure Radar agree.

Names are real definition names from the game's localization files (base game and DLCs).
Run: python tests/test_containers.py
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

for mod in ("unrealsdk", "unrealsdk.hooks", "unrealsdk.unreal", "mods_base", "ui_utils"):
    sys.modules[mod] = MagicMock()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import auto_pickup  # noqa: E402
import treasure_radar  # noqa: E402

TREASURE = [
    "InteractiveObj_DahlEpic",  # red chest
    "InteractiveObj_TreasureChest", "InteractiveObj_TreasureChest_Golden", "InteractiveObj_TreasureChest_Snow",
    "InteractiveObj_BanditWeaponChest", "InteractiveObj_BanditChest", "InteractiveObj_DahlWeaponChest",
    "InteractiveObj_HyperionChest", "InteractiveObj_HypWeaponChest", "InteractiveObj_EpicChest_Dahl_BigBoy",
    "InteractiveObj_TreasureChest_MidgetBandit",  # trap version
    "InteractiveObj_PirateChest_Epic", "InteractiveObj_Orchid_Flatbed_EpicChestRed", "InteractiveObj_NastChest_Epic",
    "InteractiveObj_DiceChest", "InteractiveObj_Iris_HyperionChest",
]
JUNK = [
    "InteractiveObj_Bandit_Ammo", "InteractiveObj_Bandit_Cooler", "InteractiveObj_Cashbox",
    "InteractiveObj_Safe", "InteractiveObj_StrongBox", "InteractiveObj_StorageLocker", "InteractiveObj_Dumpster",
    "InteractiveObj_Toilet", "InteractiveObj_MetalCrate", "InteractiveObj_MilitaryCrate", "InteractiveObj_BullymongPile",
    "InteractiveObj_Dumpster_MidgetHyperion",  # trap version
    "InteractiveObj_AmmoChest", "InteractiveObj_CashChest", "InteractiveObj_PirateChest_Ammo",  # DLC junk "chests"
]

for name in TREASURE + JUNK:
    expected = name in TREASURE
    for mod in (auto_pickup, treasure_radar):
        assert mod.is_treasure(name) == expected, f"{mod.__name__}: {name} should be {'treasure' if expected else 'junk'}"
WEAPON_CHESTS = [n for n in TREASURE if "WeaponChest" in n]
assert len(WEAPON_CHESTS) == 3
for name in TREASURE:
    for mod in (auto_pickup, treasure_radar):
        assert mod.is_weapon_chest(name) == (name in WEAPON_CHESTS), f"{mod.__name__}: {name}"
for name in ("Pistol_Maliwan_5_ThunderballFists", "AR_Bandit", "SG_Torgue_4_VeryRare", ""):
    assert auto_pickup.rank_from_name(name) == treasure_radar.rank_from_name(name), name
print(f"ok: {len(TREASURE)} treasure, {len(JUNK)} junk, both mods agree")
