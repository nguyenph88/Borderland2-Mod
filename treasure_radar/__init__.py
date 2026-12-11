"""Treasure Radar: markers through walls on treasure chests, vault symbols and good drops.

Only reads the game and draws on the HUD; it never opens or picks up anything (Auto Pickup does
that). A chest's marker goes away once it's opened, a drop's once it's picked up.
"""

import json
import math
import re
from pathlib import Path

import unrealsdk
from mods_base import ENGINE, BoolOption, SliderOption, SpinnerOption, build_mod, get_pc, hook, keybind
from ui_utils import show_hud_message
from unrealsdk import logging
from unrealsdk.hooks import Type
from unrealsdk.unreal import WeakPointer

__version__ = "1.1"
__author__ = "Peter Nguyen"

# --- Options -----------------------------------------------------------------
mark_chests = BoolOption("Mark Treasure Chests", True, description="Red, pirate, Hyperion... chests not opened yet.")
mark_weapon_chests = BoolOption(
    "Mark Weapon Chests", False, description="The plain long weapon chests (Auto Pickup can open these for you)."
)
show_height = BoolOption(
    "Show Height", True,
    description="Adds 'up 12m' / 'down 8m' to the label: on a roof, underground, or on your level.",
)
DROP_MODES = ["Off", "Purple+", "Legendary"]
mark_drops = SpinnerOption(
    "Mark Drops", "Legendary", DROP_MODES,
    description="Marks gear on the ground (named uniques count as legendary). A legendary drop "
                "also shows a message once, in case your backpack is full.",
)
mark_vault = BoolOption("Mark Vault Symbols", True, description="The hidden Cult of the Vault symbols.")
max_distance = SliderOption(
    "Max Distance (m)", 0, 0, 500, step=25,
    description="Only show markers closer than this. 0 = the whole map. ~50 = 'hint' mode.",
)

visible = True


@keybind("Toggle Treasure Radar", "NumPadOne")  # Unreal's name for numpad 1
def toggle_radar() -> None:
    global visible
    visible = not visible
    show_hud_message("Treasure Radar", "on" if visible else "off")


# --- What is what --------------------------------------------------------------
# Same rule as auto_pickup's (tests/test_containers.py keeps the two copies in step).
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
    # symbols, levers had neither.
    return io.BalanceDefinitionState.BalanceDefinition is not None or len(io.Loot) > 0


def chest_style(name: str) -> tuple[str, tuple[int, int, int]]:
    n = name.lower()
    if "golden" in n:
        return "Golden Chest", (255, 215, 0)
    if "epic" in n:
        return "Red Chest", (255, 60, 60)
    if "weaponchest" in n:
        return "Weapon Chest", (235, 235, 235)
    return "Chest", (120, 200, 255)


# Rarity from the balance name; same as auto_pickup's rank_from_name (tested in test_rarity.py).
RARITY_WORDS = (("legendary", 4), ("veryrare", 3), ("alien", 3), ("uncommon", 1), ("common", 0), ("rare", 2))


def rank_from_name(name: str) -> int:
    name = name.lower()
    for word, rank in RARITY_WORDS:
        if word in name:
            return rank
    # Numbered, no rarity word = named unique, but grades 1-2 are common/uncommon
    # (GM_AreaEffect_1_NoInterp, a common grenade, was marked orange).
    grade = re.search(r"_(\d)_", name)
    if grade and int(grade[1]) <= 2:
        return int(grade[1]) - 1
    return 4 if (not name or grade) else 0


def usable(io) -> bool:
    # bCanBeUsed reads like (1, 0) and turns (0, 0) once opened (seen 30+ times, 2026-12-09).
    flag = io.bCanBeUsed
    return bool(flag if isinstance(flag, (bool, int)) else flag[0])


# --- Finding targets (twice a second) ------------------------------------------
targets: list[tuple[WeakPointer, str, tuple[int, int, int]]] = []
announced: set[str] = set()  # legendary drops already announced
ticks = 0


# A discovered vault symbol stays visible and bCanBeUsed: the game keeps no "found" flag on it we
# could read, so we record the E press ourselves. Walking past one no longer counts (2026-12-11:
# the old 8 m proximity rule hid a symbol the user only passed).
FOUND_FILE = Path(__file__).with_name("found_vaults.json")  # gitignored; survives restarts
found_vaults: set[str] = set(json.loads(FOUND_FILE.read_text())) if FOUND_FILE.exists() else set()


def vault_key(io) -> str:
    return f"{ENGINE.GetCurrentWorldInfo().GetMapName()}:{io.Name}"  # level-placed: stable names


def is_vault(io) -> bool:
    definition = io.InteractiveObjectDefinition
    return definition is not None and "vault" in str(definition.Name).lower()  # IO_VaultRoy


# Pressing E calls UsedBy. Auto Pickup also calls it, but only on loot containers, never on these.
@hook("WillowGame.WillowInteractiveObject:UsedBy", Type.POST)
def vault_used(io, _args, _ret, _func) -> None:
    if is_vault(io) and (key := vault_key(io)) not in found_vaults:
        found_vaults.add(key)
        FOUND_FILE.write_text(json.dumps(sorted(found_vaults)))
        logging.info(f"[TreasureRadar] vault symbol found: {key}")


def refresh(pc) -> None:
    found = []
    if mark_chests.value or mark_weapon_chests.value or mark_vault.value:
        for io in unrealsdk.find_all("WillowInteractiveObject"):  # exact: vendors/buttons are subclasses
            try:
                definition = io.InteractiveObjectDefinition
                if definition is None or io.bDeleteMe or io.bHidden or not usable(io):
                    continue
                name = str(definition.Name)
                if is_treasure(name) and is_loot_container(io):
                    wanted = mark_weapon_chests.value if is_weapon_chest(name) else mark_chests.value
                    if wanted:
                        found.append((WeakPointer(io), *chest_style(name)))
                elif mark_vault.value and is_vault(io) and vault_key(io) not in found_vaults:
                    found.append((WeakPointer(io), "Vault Symbol", (200, 110, 255)))
            except Exception:
                continue
    if mark_drops.value != "Off":
        need = 4 if mark_drops.value == "Legendary" else 3
        globals_ = pc.GetWillowGlobals()
        for pickup in list(globals_.PickupList) if globals_ is not None else []:
            try:
                item = pickup.Inventory
                if pickup.bDeleteMe or item is None:
                    continue
                bal = getattr(item.DefinitionData, "BalanceDefinition", None)
                if bal is None:  # money, ammo, health
                    continue
                name = str(bal.Name)
                rank = rank_from_name(name)
                if rank < need:
                    continue
                color = (255, 140, 0) if rank == 4 else (170, 80, 255)
                found.append((WeakPointer(pickup), name, color))
                key = str(pickup)
                if rank == 4 and key not in announced:
                    announced.add(key)
                    show_hud_message("Treasure Radar", f"Legendary dropped: {name}")
                    logging.info(f"[TreasureRadar] legendary dropped: {name}")
            except Exception:
                continue
    targets[:] = found


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def radar_tick(pc, _args, _ret, _func) -> None:
    global ticks
    ticks += 1
    if ticks % 30 or pc.Pawn is None:
        return
    try:
        refresh(pc)
    except Exception as ex:
        logging.warning(f"[TreasureRadar] refresh failed: {ex!r}")


# --- Drawing (every frame) -------------------------------------------------------
draw_error_logged = False


font = None


def label_font():
    """BL2's own UI font if it's there, else the engine's small font. Logged once."""
    global font
    if font is None:
        try:
            font = unrealsdk.find_object("Font", "UI_Fonts.Font_Willowbody_18pt")
        except Exception:
            font = ENGINE.GetSmallFont()
        logging.info(f"[TreasureRadar] label font: {font}")
    return font


def project(cam, pitch, yaw, fov, width, height, loc):
    """World point -> (screen x, screen y), or None if behind the camera.

    Canvas.Project doesn't work in the viewport's PostRender (no scene view there: every marker
    landed on the crosshair, 2026-12-09), so this does the math. Unreal axes: X forward, Y right,
    Z up; rotator units are 65536 per turn; fov is horizontal, in degrees.
    """
    p, y = pitch * math.tau / 65536, yaw * math.tau / 65536
    cp, sp, cy, sy = math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    d = (loc[0] - cam[0], loc[1] - cam[1], loc[2] - cam[2])
    ahead = d[0] * cp * cy + d[1] * cp * sy + d[2] * sp
    if ahead <= 1:
        return None
    right = -d[0] * sy + d[1] * cy
    up = -d[0] * sp * cy - d[1] * sp * sy + d[2] * cp
    scale = (width / 2) / math.tan(math.radians(fov) / 2)
    return width / 2 + right / ahead * scale, height / 2 - up / ahead * scale


@hook("WillowGame.WillowGameViewportClient:PostRender", Type.POST)
def draw(_obj, args, _ret, _func) -> None:
    global draw_error_logged
    if not visible or not targets:
        return
    try:
        pc = get_pc()
        if pc is None or pc.Pawn is None:
            return
        canvas = args.Canvas
        canvas.Font = label_font()
        c = pc.CalcViewActorLocation
        cam = (c.X, c.Y, c.Z)
        rot = pc.Rotation  # the view direction in first person
        try:
            fov = pc.GetFOVAngle()  # changes when zoomed/scoped
        except Exception:
            fov = 90.0
        width, height = canvas.ClipX, canvas.ClipY
        limit = max_distance.value
        for ptr, label, (r, g, b) in targets:
            obj = ptr()
            if obj is None:
                continue
            o = obj.Location
            loc = (o.X, o.Y, o.Z)
            meters = math.dist(cam, loc) / 100  # ponytail: ~1 unit = 1 cm, roughly
            if limit and meters > limit:
                continue
            screen = project(cam, rot.Pitch, rot.Yaw, fov, width, height, loc)
            if screen is None or not (0 <= screen[0] <= width and 0 <= screen[1] <= height):
                continue  # behind you or off screen
            x, y = screen
            size = max(10.0, 40.0 - meters / 10)  # closer = bigger box
            canvas.SetDrawColor(r, g, b, 255)
            canvas.SetPos(x - size / 2, y - size / 2)
            canvas.DrawBox(size, size)
            canvas.SetPos(x - size / 2, y + size / 2 + 2)
            text = f"{label}  {meters:.0f}m"
            rise = (loc[2] - cam[2]) / 100
            if show_height.value and abs(rise) >= 3:  # ponytail: 3 m = about one storey
                text += f"  ({'up' if rise > 0 else 'down'} {abs(rise):.0f}m)"
            # Every argument given: an optional one left out arrives as 0, not its default, and
            # a 0 text scale drew nothing (2026-12-09).
            canvas.DrawText(text, False, 1.0, 1.0)
    except Exception as ex:
        if not draw_error_logged:  # every frame: log once, not 60x a second
            draw_error_logged = True
            logging.warning(f"[TreasureRadar] drawing failed: {ex!r}")


build_mod(
    name="Treasure Radar",
    description="Markers through walls on treasure chests, vault symbols and legendary drops. Numpad 1 toggles.",
    auto_enable=True,
    options=[mark_chests, mark_weapon_chests, mark_drops, mark_vault, max_distance, show_height],
    keybinds=[toggle_radar],
)
