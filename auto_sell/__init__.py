"""Auto Sell: when you open a vendor, sells the backpack gear that matches the options.
Favorites are never sold; anything you marked as trash always is. Equipped gear isn't in the
backpack, so it's never touched.

How: every matching non-favorite backpack item is marked trash, then the game's own
InventoryManager.SellAllTrash() sells all trash and pays you (as apple1417's Alt Use Vendors
does). Vendor-open hook VendingMachineExGFxMovie:Start (POST), as in apple1417's vendor_edit.
Unconfirmed in game: that setting item.Mark directly sticks (the log reports any item left unsold).
"""

import unrealsdk
from mods_base import SliderOption, SpinnerOption, build_mod, get_pc, hook
from ui_utils import show_hud_message
from unrealsdk import logging
from unrealsdk.hooks import Type

from auto_pickup import rank_from_name  # ponytail: Auto Pickup's rarity rule, one copy to fix

__version__ = "0.1"
__author__ = "Peter Nguyen"

# Rank sold = index - 1 (rank_from_name: 0 common ... 3 very rare/E-tech, 4 legendary/unique).
RARITIES = ["Off", "Common", "Uncommon", "Rare", "Very Rare"]
max_rarity = SpinnerOption(
    "Sell Rarity At or Below", "Uncommon", RARITIES,
    description="Sell gear of this rarity or lower. Legendaries and named uniques are never sold by rarity.",
)
levels_below = SliderOption(
    "Sell Levels Below Mine", 0, 0, 50,
    description="Also sell gear more than this many levels below your character, any rarity. 0 = off.",
)

PlayerMark = unrealsdk.find_enum("PlayerMark")


def should_sell(item, my_level: int) -> bool:
    if item.Mark == PlayerMark.PM_Favorite:
        return False
    if item.Mark == PlayerMark.PM_Trash:
        return True
    data = item.DefinitionData
    bal = getattr(data, "BalanceDefinition", None)
    if bal is None or "Mission" in item.Class.Name:  # not gear
        return False
    cap = RARITIES.index(max_rarity.value) - 1
    if cap >= 0 and rank_from_name(str(bal.Name)) <= cap:
        return True
    level = getattr(data, "ManufacturerGradeIndex", 0) or 0  # the item's level
    return bool(levels_below.value and level and my_level and level < my_level - levels_below.value)


def label(item) -> str:
    bal = getattr(item.DefinitionData, "BalanceDefinition", None)
    return str(bal.Name) if bal is not None else str(item.Class.Name)


@hook("WillowGame.VendingMachineExGFxMovie:Start", Type.POST)
def on_vendor(*_) -> None:
    try:
        pc = get_pc()
        inv = pc.GetPawnInventoryManager()  # None when not the host
        if inv is None:
            return
        my_level = getattr(pc.PlayerReplicationInfo, "ExpLevel", 0) or 0
        selling = [item for item in inv.Backpack if item is not None and should_sell(item, my_level)]
        if not selling:
            return
        value = sum(item.GetMonetaryValue() for item in selling)
        names = [label(item) for item in selling]
        for item in selling:
            item.Mark = PlayerMark.PM_Trash
        inv.SellAllTrash()
        left = sum(1 for item in inv.Backpack if item in selling)
        show_hud_message("Auto Sell", f"Sold {len(selling) - left} items for ${value:,}")
        logging.info(f"[AutoSell] sold {len(selling) - left}/{len(selling)} for ${value:,}: {names}")
        if left:
            logging.warning(f"[AutoSell] {left} marked items were not sold")
    except Exception as ex:
        logging.warning(f"[AutoSell] selling failed: {ex!r}")


build_mod(
    name="Auto Sell",
    description="Opening a vendor sells backpack gear at or below the chosen rarity, or too far below your "
    "level. Favorites are never sold; trash-marked items always are.",
    options=[max_rarity, levels_below],
)
