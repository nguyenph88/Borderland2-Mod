"""Auto Pickup: collects loot within range of the player, filtered by the Mods menu options."""

import math
import re

import unrealsdk
from mods_base import BoolOption, GroupedOption, SliderOption, SpinnerOption, build_mod, hook
from unrealsdk import logging
from unrealsdk.hooks import Block, Type

__version__ = "1.2"
__author__ = "Peter Nguyen"

# PlayerTick runs every frame; scanning every 15th frame is ~4x a second at 60 fps.
SCAN_EVERY_TICKS = 15

# --- Options (shown in Mods > Auto Pickup) -----------------------------------
range_percent = SliderOption(
    "Range (%)", 200, 100, 1000, step=25,
    description="Pickup range as a percent of the normal 'press E' distance.",
)

open_junk = BoolOption(
    "Auto-open Junk Containers", True,
    description="Opens ammo boxes, coolers, safes, lockers, dumpsters, piles... within range, like pressing E.",
)
open_weapon_chests = BoolOption(
    "Auto-open Weapon Chests", True, description="The plain long weapon chests (Bandit, Dahl, Hyperion)."
)
open_treasure = BoolOption(
    "Auto-open Treasure Chests", False,
    description="Also opens the other chests (red, pirate, Hyperion...). Off = they're yours to find "
                "(Treasure Radar marks them). The Golden Chest is never opened: it costs keys.",
)

pick_money = BoolOption("Money & Eridium", True)
pick_ammo = BoolOption("Ammo & Health", True)
pick_weapons = BoolOption("Weapons", True)
pick_shields = BoolOption("Shields", True)
pick_grenades = BoolOption("Grenade Mods", True)
pick_relics = BoolOption("Relics", True)
pick_class_mods = BoolOption("Class Mods", True)
pick_other = BoolOption(
    "Skins & Other", True, description="Heads/skins, mission items and anything not listed above."
)

levels_below = SliderOption(
    "Max Levels Below Me", 80, 0, 80,
    description="Leave gear more than this many levels below your character on the ground. "
                "Follows your level as you play. 80 = keep any level. Not applied to money/ammo/skins.",
)

RARITIES = ["Any", "Green+", "Blue+", "Purple+", "Orange only"]
min_rarity = SpinnerOption(
    "Minimum Rarity", "Any", RARITIES,
    description="Leave gear below this rarity on the ground. Unique/legendary items are always picked up.",
)

el_none = BoolOption("Non-elemental", True)
el_fire = BoolOption("Fire", True)
el_shock = BoolOption("Shock", True)
el_corrosive = BoolOption("Corrosive", True)
el_slag = BoolOption("Slag", True)
el_explosive = BoolOption("Explosive", True)

OPTIONS = [
    range_percent,
    open_junk,
    open_weapon_chests,
    open_treasure,
    GroupedOption("Pick Up", [
        pick_money, pick_ammo, pick_weapons, pick_shields,
        pick_grenades, pick_relics, pick_class_mods, pick_other,
    ]),
    levels_below,
    min_rarity,
    GroupedOption("Weapon Elements", [
        el_none, el_fire, el_shock, el_corrosive, el_slag, el_explosive,
    ]),
]

# Class-name token -> option. Checked in order.
GEAR = (
    ("Weapon", pick_weapons),
    ("Shield", pick_shields),
    ("Grenade", pick_grenades),
    ("Artifact", pick_relics),
    ("ClassMod", pick_class_mods),
)

# Word in the weapon's elemental part name -> option.
# ponytail: name matching; a weapon whose element is built in rather than rolled as a part
# (some legendaries) counts as non-elemental. Read its damage type if that matters.
ELEMENTS = (
    ("fire", el_fire),
    ("incendiary", el_fire),
    ("shock", el_shock),
    ("corrosive", el_corrosive),
    ("slag", el_slag),
    ("amp", el_slag),
    ("explosive", el_explosive),
)


# --- Filters -----------------------------------------------------------------
def definition_of(item):
    # Weapons carry WeaponDefinitionData (WeaponTypeDefinition); everything else
    # carries ItemDefinitionData (ItemDefinition).
    data = item.DefinitionData
    return getattr(data, "ItemDefinition", None) or getattr(data, "WeaponTypeDefinition", None)


def weapon_element(item) -> BoolOption:
    part = getattr(item.DefinitionData, "ElementalPartDefinition", None)
    name = str(getattr(part, "Name", "")).lower() if part is not None else ""
    return next((opt for word, opt in ELEMENTS if word in name), el_none)


# Rarity from the gear's balance name, as seen in game (2026-12-09): "AR_Bandit" (no rarity
# word = common), "Pistol_Dahl_2_Uncommon", "ItemGrade_Gear_Shield_Standard_01_Common".
# Checked in order: "veryrare" before "rare", "uncommon" before "common".
RARITY_WORDS = (("legendary", 4), ("veryrare", 3), ("alien", 3), ("uncommon", 1), ("common", 0), ("rare", 2))
UNIQUE = 4  # a named item (e.g. ..._5_ThunderballFists): always kept
left_behind: set[str] = set()  # pickups already logged as left on the ground


def rarity_rank(item) -> int:
    bal = getattr(item.DefinitionData, "BalanceDefinition", None)
    return rank_from_name(str(bal.Name) if bal is not None else "")


def rank_from_name(name: str) -> int:
    name = name.lower()
    for word, rank in RARITY_WORDS:
        if word in name:
            return rank
    # No rarity word: a plain "Maker_Type" name is common; a numbered one is a named unique.
    # ponytail: name heuristic; anything odd lands on "unique", so it's kept, never lost.
    # Grades 1-2 are common/uncommon though: GM_AreaEffect_1_NoInterp is a plain common grenade.
    grade = re.search(r"_(\d)_", name)
    if grade and int(grade[1]) <= 2:
        return int(grade[1]) - 1
    return UNIQUE if (not name or grade) else 0


my_level = 0  # character level, read each scan


def wanted(item) -> bool:
    cls = item.Class.Name
    if "Customization" in cls or "Mission" in cls:
        return pick_other.value
    if "Usable" in cls:  # money, eridium, ammo, health vials, etc.
        definition = str(definition_of(item)).lower()
        if "currency" in definition:
            return pick_money.value
        if "ammo" in definition or "health" in definition:
            return pick_ammo.value
        return pick_other.value

    gear = next((opt for token, opt in GEAR if token in cls), None)
    if gear is None:
        return pick_other.value
    if not gear.value:
        return False
    level = getattr(item.DefinitionData, "GameStage", 0) or 0
    if level and my_level and level < my_level - levels_below.value:
        return False
    if rarity_rank(item) < RARITIES.index(min_rarity.value):
        key = str(item)
        if key not in left_behind:  # once per item, so the log stays readable
            left_behind.add(key)
            bal = getattr(item.DefinitionData, "BalanceDefinition", None)
            logging.info(f"[AutoPickup] left (rarity) {bal.Name if bal else item.Class.Name}")
        return False
    if "Weapon" in cls:
        return weapon_element(item).value
    return True


# --- Loop --------------------------------------------------------------------
ticks_left = 0
scans = 0
picking_up = False
# UniqueIds of items that have been in our inventory. Anything we drop on purpose
# keeps its id, so it is not sucked straight back up.
owned_ids: set[int] = set()


def unique_id(item) -> int:
    data = item.DefinitionData
    return getattr(data, "UniqueId", 0) if data is not None else 0


def remember_owned(pc) -> None:
    items = []
    backpack = pc.GetPawnInventoryManager()
    if backpack is not None:
        items += list(backpack.Backpack)
    inv = pc.Pawn.InvManager
    if inv is not None:
        for chain in (inv.InventoryChain, inv.ItemChain):  # equipped weapons / gear
            while chain is not None:
                items.append(chain)
                chain = chain.Inventory
    owned_ids.update(uid for uid in map(unique_id, items) if uid)


# --- Containers --------------------------------------------------------------
opened: set[str] = set()  # objects already used this map, so each is opened once
seen_other: set[str] = set()  # non-container definitions already logged
tried: set[str] = set()  # pickups already logged as "trying"


# Same rule as treasure_radar's (tests/test_containers.py keeps the two copies in step).
# The game files real chests under ChestGrades (TreasureChest, DahlEpic = red chest, *WeaponChest,
# BanditChest, HyperionChest) and junk under LootableGrades; the DLCs follow the same naming
# (PirateChest_Epic, NastChest_Epic), except their AmmoChest/CashChest, which are junk boxes.
def is_treasure(name: str) -> bool:
    n = name.lower()
    return ("chest" in n or "epic" in n) and "ammo" not in n and "cash" not in n


def is_weapon_chest(name: str) -> bool:
    return "weaponchest" in name.lower()


def is_loot_container(io) -> bool:
    # Every container scanned 2026-12-09 had a loot balance and a Loot list; barrels, vault
    # symbols, levers had neither. Works for DLC containers, whose packages are named otherwise.
    return io.BalanceDefinitionState.BalanceDefinition is not None or len(io.Loot) > 0


def open_containers(pc, me, max_dist) -> bool:
    """Opens containers in range. True if any was opened this call."""
    any_opened = False
    # exact class: vending machines and elevator buttons are subclasses
    for io in unrealsdk.find_all("WillowInteractiveObject"):
        try:
            definition = io.InteractiveObjectDefinition
            if definition is None or io.bDeleteMe:
                continue
            loc = io.Location
            if math.dist((loc.X, loc.Y, loc.Z), (me.X, me.Y, me.Z)) > max_dist:
                continue
            key = str(io)
            if key in opened:
                continue
            path = str(definition)
            if not is_loot_container(io):
                if path not in seen_other:  # logged once, to spot containers we miss
                    seen_other.add(path)
                    logging.info(f"[AutoPickup] not a container: {path}")
                continue
            name = str(definition.Name)
            if "golden" in name.lower():  # the Golden Chest spends Golden Keys: never
                continue
            if is_weapon_chest(name):
                allowed = open_weapon_chests.value
            else:
                allowed = open_treasure.value if is_treasure(name) else open_junk.value
            if not allowed:
                continue
            opened.add(key)
            any_opened = True
            # Logged *before* the native call: if the game crashes, this is the last line.
            logging.info(f"[AutoPickup] opening {path}")
            # ponytail: UsedBy runs locally; fine offline/as host, a co-op client would need ServerUse.
            io.UsedBy(pc.Pawn)
        except Exception as ex:
            logging.warning(f"[AutoPickup] could not open container: {ex!r}")
    return any_opened


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def player_tick(pc, _args, _ret, _func) -> None:
    global ticks_left, picking_up, scans, my_level
    ticks_left -= 1
    if ticks_left > 0:
        return
    ticks_left = SCAN_EVERY_TICKS

    globals_ = pc.GetWillowGlobals()
    if pc.Pawn is None or globals_ is None:  # loading screen / dead
        opened.clear()  # a reloaded map has fresh, closed chests with the same names
        tried.clear()
        return

    my_level = getattr(pc.PlayerReplicationInfo, "ExpLevel", 0) or 0
    try:
        remember_owned(pc)
    except Exception as ex:
        logging.warning(f"[AutoPickup] could not read inventory: {ex!r}")
    max_dist = globals_.GetGlobalsDefinition().PlayerInteractionDistance * range_percent.value / 100
    me = pc.CalcViewActorLocation

    scans += 1
    if (open_junk.value or open_weapon_chests.value or open_treasure.value) and scans % 4 == 0:  # find_all walks every object; ~1x a second
        if open_containers(pc, me, max_dist):
            return  # let the loot finish spawning; the next scan picks it up

    # Copy the list: a successful pickup removes the entry from PickupList mid-loop.
    for pickup in list(globals_.PickupList):
        try:
            # The game's own "can this be picked up yet" flag (false while still spawning
            # out of a container, etc.), and actors already being destroyed.
            if pickup.bDeleteMe or not pickup.bPickupable:
                continue
            item = pickup.Inventory
            if item is None or item.Class is None:
                continue
            uid = unique_id(item)
            if uid and uid in owned_ids:
                continue
            loc = pickup.Location
            if math.dist((loc.X, loc.Y, loc.Z), (me.X, me.Y, me.Z)) > max_dist:
                continue
            if not wanted(item):
                continue
            # Captured before: a picked-up item is destroyed, don't touch it after.
            # The balance name usually carries the rarity (e.g. ..._4_Rare), handy in the log.
            balance = getattr(item.DefinitionData, "BalanceDefinition", None)
            label = f"{item.Class.Name} {definition_of(item)} [{balance.Name if balance else '-'}]"
            key = str(pickup)
            if key not in tried:  # once per item, so a full backpack doesn't flood the log
                tried.add(key)
                logging.info(f"[AutoPickup] trying {label}")  # before the native call, as above
            before = len(globals_.PickupList)
            picking_up = True
            try:
                pc.PickupPickupable(pickup, False)
            finally:
                picking_up = False
            if len(globals_.PickupList) < before:
                logging.info(f"[AutoPickup] picked {label}")
        except Exception as ex:  # one bad pickup must not stop the rest
            logging.warning(f"[AutoPickup] skipped one: {ex!r}")


# When the backpack is full, hide the "inventory full" toast and the item's hop,
# but only for our attempts; manual pickups still show them.
@hook("WillowGame.WillowPlayerController:ClientDisplayPickupFailedMessage", Type.PRE)
def hide_full_message(*_):
    return Block if picking_up else None


@hook("WillowGame.WillowPickup:FailedPickup", Type.PRE)
def hide_failed_hop(*_):
    return Block if picking_up else None


build_mod(
    name="Auto Pickup",
    description="Picks up loot within range automatically. Items you drop stay dropped.",
    auto_enable=True,
    options=OPTIONS,
)
