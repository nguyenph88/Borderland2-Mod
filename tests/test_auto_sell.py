"""Checks Auto Sell's what-to-sell rule outside the game (the SDK modules are stubbed).

Run: python tests/test_auto_sell.py
"""

import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

for mod in ("unrealsdk", "unrealsdk.hooks", "mods_base", "ui_utils"):
    sys.modules[mod] = MagicMock()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import auto_sell  # noqa: E402

Mark = auto_sell.PlayerMark
auto_sell.max_rarity = NS(value="Uncommon")
auto_sell.levels_below = NS(value=0)


def item(balance: str, level: int = 30, mark=Mark.PM_Standard, cls: str = "WillowWeapon"):
    data = NS(BalanceDefinition=NS(Name=balance), ManufacturerGradeIndex=level)
    return NS(Mark=mark, DefinitionData=data, Class=NS(Name=cls))


ME = 30
assert auto_sell.should_sell(item("Pistol_Dahl_2_Uncommon"), ME)
assert auto_sell.should_sell(item("AR_Bandit"), ME)  # no rarity word = common
assert not auto_sell.should_sell(item("Pistol_Jakobs_3_Rare"), ME)
assert not auto_sell.should_sell(item("AR_Bandit", mark=Mark.PM_Favorite), ME)  # favorite: never
assert auto_sell.should_sell(item("SG_Torgue_5_Legendary_X", mark=Mark.PM_Trash), ME)  # trash: always
assert not auto_sell.should_sell(item("Pistol_Maliwan_5_ThunderballFists"), ME)  # unique

auto_sell.levels_below = NS(value=5)
assert auto_sell.should_sell(item("Pistol_Jakobs_3_Rare", level=20), ME)  # 10 below: sold
assert not auto_sell.should_sell(item("Pistol_Jakobs_3_Rare", level=26), ME)  # 4 below: kept

auto_sell.max_rarity = NS(value="Off")
auto_sell.levels_below = NS(value=0)
assert not auto_sell.should_sell(item("AR_Bandit"), ME)  # both off: only trash sells
print("ok: auto sell rules")
