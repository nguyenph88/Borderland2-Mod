"""Trainer: offline cheats, controlled from Mods > Trainer (Numpad 2 ghost mode, Numpad 3 hit aura).

Rewritten from apple1417's "Apple's Borderlands Cheats"
(github.com/apple1417/willow2-sdk-mods), used as a reference for which game
functions to hook. Every hook is always on while the mod is enabled and checks its
option, so turning an option off takes effect immediately.

Derived from GPL-3.0 code, so this folder is licensed GPL-3.0 (see LICENSE here),
unlike the rest of the repo.
"""

import math
import sys
import time

import unrealsdk
from mods_base import (
    ENGINE,
    BoolOption,
    ButtonOption,
    GroupedOption,
    SliderOption,
    SpinnerOption,
    build_mod,
    get_pc,
    hook,
    keybind,
)
from ui_utils import show_hud_message
from unrealsdk.hooks import Block, Type, prevent_hooking_direct_calls
from unrealsdk.unreal import WeakPointer

__version__ = "1.0"
__author__ = "Peter Nguyen"

OFF = "Off"


def hud(msg: str) -> None:
    show_hud_message("Trainer", msg)


def my_pawn():
    pc = get_pc(possibly_loading=True)
    return pc.Pawn if pc is not None else None


# --- God mode ----------------------------------------------------------------
GOD_ONE_HP = "1 HP (never die)"
GOD_FULL = "Full (no damage)"
god_mode = SpinnerOption(
    "God Mode", OFF, [OFF, GOD_ONE_HP, GOD_FULL],
    description="1 HP: you take damage but health never drops below 1. Full: no damage, no knockback.",
)


@hook("WillowGame.WillowPlayerPawn:TakeDamage")
def god_take_damage(obj, _args, _ret, _func):
    if god_mode.value == GOD_FULL and obj == my_pawn():
        return Block
    return None


@hook("Engine.Pawn:SetHealth")
def god_set_health(obj, args, _ret, func):
    if god_mode.value == GOD_ONE_HP and args.NewHealth < 1 and obj == my_pawn():
        with prevent_hooking_direct_calls():
            func(1)
        return Block
    return None


# --- Ammo --------------------------------------------------------------------
AMMO_RESERVE = "Infinite reserve"
AMMO_NO_RELOAD = "No reload"
infinite_ammo = SpinnerOption(
    "Infinite Ammo", OFF, [OFF, AMMO_RESERVE, AMMO_NO_RELOAD],
    description="Infinite reserve: you still reload, but ammo never runs out. "
    "No reload: the magazine never empties. Both include infinite grenades.",
)


@hook("WillowGame.WillowPlayerController:ConsumeProjectileResource")
def ammo_grenades(obj, _args, _ret, _func):
    return Block if infinite_ammo.value != OFF and obj == get_pc() else None


@hook("WillowGame.WillowWeapon:ConsumeAmmo")
def ammo_weapon(obj, _args, _ret, _func):
    if infinite_ammo.value == OFF:
        return None
    pawn = my_pawn()
    if pawn is None or obj not in (pawn.Weapon, pawn.OffHandWeapon):
        return None
    if infinite_ammo.value == AMMO_NO_RELOAD:
        obj.RefillClip()
    return Block


# --- Recoil / spread / sway --------------------------------------------------
# BL2 mechanics from zuhuHix/BL2_ReBased docs/verification/NATIVE_WEAPON_TRIGGER_AMMO.md:
# each shot calls AddWeaponKick (view kick = recoil); the aim cone is the controller's
# AccuracyPool value, applied in GetAdjustedAimFor, plus the weapon's own cone in AddSpread;
# scope wander is scaled by that same pool value.
no_recoil = BoolOption("No Recoil", False, description="Your view doesn't kick up or sideways when firing.")
no_spread = BoolOption(
    "No Spread / Sway", False,
    description="Every shot lands dead centre, the crosshair stays closed, and scopes don't drift. "
    "Shotgun pellets all hit the same spot.",
)
KICK_FIELDS = ("TargetVerticalKickAmt", "TargetHorizontalKickAmt", "CurrentVerticalKickAmt", "CurrentHorizontalKickAmt")
TIGHT = 0.01  # not 0: the crosshair size divides by it
pool_originals: dict[str, tuple[float, float]] = {}  # pool -> (min, max) before we pinned it


def accuracy_pools(pc):
    for name in ("AccuracyPool", "OffHandAccuracyPool"):
        pool = getattr(getattr(pc, name, None), "Data", None)
        if pool is not None:
            yield pool


def restore_pools(_opt=None, new_value: bool = False) -> None:
    if new_value:
        return
    pc = get_pc(possibly_loading=True)
    if pc is not None:
        for pool in accuracy_pools(pc):
            if (orig := pool_originals.get(str(pool))) is not None:
                pool.MinValue, pool.MaxValue = orig
    pool_originals.clear()


no_spread.set_on_change(restore_pools)


@hook("WillowGame.WillowPlayerController:AddWeaponKick")
def recoil_block_kick(obj, _args, _ret, _func):
    return Block if no_recoil.value and obj == get_pc() else None


@hook("WillowGame.WillowPlayerController:GetAdjustedAimFor")
def spread_aim(obj, _args, _ret, _func):
    # Skip the accuracy cone: aim exactly where the view points.
    return (Block, obj.Rotation) if no_spread.value and obj == get_pc() else None


@hook("WillowGame.WillowWeapon:AddSpread")
def spread_weapon(obj, args, _ret, _func):
    pawn = my_pawn()
    if obj.Owner is None or obj.Owner != pawn:  # enemies use this too
        return None
    # Hit Aura: send this shot at the target (silent aim). Done here, per shot, not in
    # GetAdjustedAimFor: the game feeds that one into the camera too, which turned the view.
    target = aura_target()
    if target is not None:
        eye = tuple_of(pawn.Location)
        pitch, yaw = aim_rotation((eye[0], eye[1], eye[2] + pawn.BaseEyeHeight), tuple_of(target.Location))
        aura_log("redirecting a shot")
        return Block, unrealsdk.make_struct("Rotator", Pitch=pitch, Yaw=yaw, Roll=0)
    # Skip the weapon's own cone.
    return (Block, args.BaseAim) if no_spread.value else None


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def recoil_spread_tick(pc, _args, _ret, _func):
    if no_recoil.value:
        # Backup in case AddWeaponKick is called natively, past our hook.
        # ponytail: per-tick zeroing; a frame of kick can slip through if the hook never fires.
        for field in KICK_FIELDS:
            if getattr(pc, field, 0):
                setattr(pc, field, 0)
        gun = getattr(pc.Pawn, "Weapon", None) if pc.Pawn is not None else None
        if gun is not None and hasattr(gun, "bDisableFireViewShake"):
            gun.bDisableFireViewShake = True
    if no_spread.value:
        global pool_warned
        try:
            for pool in accuracy_pools(pc):
                pool_originals.setdefault(str(pool), (pool.MinValue, pool.MaxValue))
                pool.MinValue = pool.MaxValue = pool.CurrentValue = TIGHT
        except Exception as ex:
            if not pool_warned:  # once, not every frame
                pool_warned = True
                unrealsdk.logging.warning(f"[Trainer] could not tighten accuracy: {ex!r}")


pool_warned = False


# --- Skill cooldown ----------------------------------------------------------
def reset_cooldowns(_opt=None, new_value: bool = True) -> None:
    pc = get_pc(possibly_loading=True)
    if new_value and pc is not None:
        pc.ResetSkillCooldown()
        pc.ResetMeleeSkillCooldown()


instant_cooldown = BoolOption(
    "Instant Cooldown", False, description="Action skill is ready again right after it ends."
).set_on_change(reset_cooldowns)


@hook("WillowGame.WillowPlayerController:StartActiveSkillCooldown")
@hook("WillowGame.WillowPlayerController:StartMeleeSkillCooldown")
def cooldown_start(obj, _args, _ret, _func):
    return Block if instant_cooldown.value and obj == get_pc() else None


# --- One-shot kills ----------------------------------------------------------
one_shot = BoolOption("One Shot Kills", False, description="Any hit from you kills the enemy (XP still counts).")


@hook("WillowGame.WillowAIPawn:TakeDamage")
@hook("WillowGame.WillowVehicle:TakeDamage")
def one_shot_damage(obj, args, _ret, _func):
    if not one_shot.value:
        return
    pc = get_pc(possibly_loading=True)
    instigator = args.InstigatedBy
    if pc is None or instigator != pc or ENGINE.GetCurrentWorldInfo().Game.IsFriendlyFire(obj, instigator.Pawn):
        return
    obj.SetShieldStrength(0)
    # Leave 1 HP so this hit is the killing blow (gives XP). Already at 1 -> 0, to avoid a loop.
    obj.SetHealth(1 if obj.GetHealth() > 1 else 0)


# --- Free shops --------------------------------------------------------------
free_shops = BoolOption("Free Shops", False, description="Buying, buyback, shop reset and Black Market cost nothing.")
shop_depth = 0  # >0 while inside a purchase call


@hook("WillowGame.WillowPlayerController:PlayerBuyBackInventory")
@hook("WillowGame.WillowPlayerController:ServerPlayerBoughtItem")
@hook("WillowGame.WillowPlayerController:ServerPlayerResetShop")
@hook("WillowGame.WillowPlayerController:ServerPurchaseBlackMarketUpgrade")
@hook("WillowGame.WillowPlayerController:ServerPurchaseSkillTreeReset")
@hook("WillowGame.WillowVendingMachineBase:GetItemStatus")  # the "can afford?" check
def shop_enter(*_):
    global shop_depth
    if free_shops.value:
        shop_depth += 1


@hook("WillowGame.WillowPlayerController:PlayerBuyBackInventory", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowPlayerController:ServerPlayerBoughtItem", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowPlayerController:ServerPlayerResetShop", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowPlayerController:ServerPurchaseBlackMarketUpgrade", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowPlayerController:ServerPurchaseSkillTreeReset", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowVendingMachineBase:GetItemStatus", Type.POST_UNCONDITIONAL)
def shop_exit(*_):
    global shop_depth
    shop_depth = max(0, shop_depth - 1)


@hook("WillowGame.WillowPlayerReplicationInfo:GetCurrencyOnHand")
def shop_fake_money(*_):
    return (Block, 0x7FFFFFFF) if shop_depth else None


@hook("WillowGame.WillowPlayerReplicationInfo:AddCurrencyOnHand")
def shop_no_spend(_obj, args, _ret, _func):
    return Block if shop_depth and args.AddValue < 0 else None


# --- Passive enemies ---------------------------------------------------------
PASSIVE_NEUTRAL = "Neutral"
PASSIVE_FRIENDLY = "Friendly"


def apply_allegiance(_opt=None, value: str | None = None) -> None:
    value = passive_enemies.value if value is None else value
    opinion = unrealsdk.find_enum("EOpinion")
    forced = {
        OFF: opinion.OPINION_Enemy,
        PASSIVE_NEUTRAL: opinion.OPINION_Neutral,
        PASSIVE_FRIENDLY: opinion.OPINION_Friendly,
    }[value]
    for name in ("GD_AI_Allegiance.Allegiance_Player", "GD_AI_Allegiance.Allegiance_Player_NoLevel"):
        allegiance = unrealsdk.find_object("PawnAllegiance", name)
        allegiance.bForceAllOtherOpinions = value != OFF
        allegiance.ForcedOtherOpinion = forced


passive_enemies = SpinnerOption(
    "Passive Enemies", OFF, [OFF, PASSIVE_NEUTRAL, PASSIVE_FRIENDLY],
    description="Neutral: enemies ignore you until attacked. Friendly: they never fight you.",
).set_on_change(apply_allegiance)


# --- Ghost (fly / noclip) ----------------------------------------------------
ghost_body = WeakPointer()


def set_ghost_speed(_opt=None, value: float | None = None) -> None:
    pc = get_pc(possibly_loading=True)
    if pc is not None and ghost_body() is not None:
        pc.SpectatorCameraSpeed = ghost_speed.value if value is None else value


ghost_speed = SliderOption(
    "Ghost Speed", 2500, 500, 20000, step=500, description="Flying speed while in ghost mode."
).set_on_change(set_ghost_speed)


@ButtonOption("Toggle Ghost Mode", description="Fly through walls (noclip). Press again to land where "
                                               "you are. Also on Numpad 2.")
def toggle_ghost(_) -> None:
    pc = get_pc()
    body = ghost_body()
    if body is None:
        ghost_body.replace(pc.Pawn)
        pc.ServerSpectate()
        pc.bCollideWorld = False
        set_ghost_speed()
        hud("Ghost mode ON")
    else:
        body.Location = pc.Location
        pc.Possess(body, True)
        ghost_body.replace(None)
        hud("Ghost mode OFF")


@keybind("Toggle Ghost Mode", "NumPadTwo")  # Unreal's name for numpad 2
def ghost_key() -> None:
    toggle_ghost.on_press(toggle_ghost)  # toggle_ghost is the ButtonOption; its action is on_press


# --- One-off actions ---------------------------------------------------------
@ButtonOption("Kill All Enemies")
def kill_all(_) -> None:
    pawn = get_pc().Pawn
    is_friendly = ENGINE.GetCurrentWorldInfo().Game.IsFriendlyFire
    players = {
        str(pool)
        for p in unrealsdk.find_all("WillowPlayerPawn")
        if (pool := p.HealthPool.Data) is not None
    }
    for pool in unrealsdk.find_all("HealthResourcePool"):
        if str(pool) in players:
            continue
        provider = pool.AssociatedProvider
        if provider is None or provider.Pawn is None or is_friendly(provider.Pawn, pawn):
            continue
        pool.CurrentValue = 0


@ButtonOption("Level Up")
def level_up(_) -> None:
    pc = get_pc()
    exp_pool = pc.ExpPool
    if pc.IsResourcePoolValid(exp_pool):
        exp_pool.Data.SetCurrentValue(0)
    pc.OnExpLevelChange(True, False)
    pc.ExpEarn(pc.GetExpPointsRequiredForLevel(pc.PlayerReplicationInfo.ExpLevel + 1), 0)
    exp_pool.Data.ApplyExpPointsToExpLevel(True)


@ButtonOption("Unlock Next OP Level")
def add_op_level(_) -> None:
    pc = get_pc()
    pri = pc.PlayerReplicationInfo
    if pri.NumOverpowerLevelsUnlocked >= pc.GetMaximumPossibleOverpowerModifier():
        hud("Already at the max OP level")
    else:
        pri.NumOverpowerLevelsUnlocked += 1
        hud(f"Unlocked OP {pri.NumOverpowerLevelsUnlocked}")


@ButtonOption("Revive Self", description="Get up from Fight For Your Life.")
def revive_self(_) -> None:
    pawn = get_pc().Pawn
    if pawn.bIsInjured and not pawn.bIsDead:
        pawn.GoFromInjuredToHealthy()
        pawn.ClientOnRevived()


@ButtonOption("Restock Shops", description="Rerolls the stock of every vending machine in this map.")
def reset_shops(_) -> None:
    shops = [s for s in unrealsdk.find_all("WillowVendingMachine") if s.Name != "Default__WillowVendingMachine"]
    for shop in shops:
        shop.ResetInventory()
    hud(f"Restocked {len(shops)} shops")


@ButtonOption("Suicide")
def suicide(_) -> None:
    get_pc().CausePlayerDeath(True)


# Each press goes to the next station in this map; the list refreshes on a new map.
travel_state: dict[str, tuple[list[str], int]] = {}


def teleport_next(station_class: str) -> None:
    names = [s.TravelDefinition.Name for s in unrealsdk.find_all(station_class) if s.TravelDefinition is not None]
    if not names:
        hud("No stations in this map")
        return
    cached, index = travel_state.get(station_class, ([], -1))
    if cached != names:
        index = -1
    index = (index + 1) % len(names)
    travel_state[station_class] = (names, index)
    get_pc().TeleportPlayerToStation(names[index])


@ButtonOption("Teleport: Next Fast Travel Station")
def tp_fast_travel(_) -> None:
    teleport_next("FastTravelStation")


@ButtonOption("Teleport: Next Map Exit")
def tp_level_transition(_) -> None:
    teleport_next("LevelTravelStation")


# --- Damage multiplier -------------------------------------------------------
# pyunrealsdk doesn't reliably let a hook rewrite TakeDamage's args, so instead of changing the
# incoming number we measure the health the hit removed and remove extra to match the multiplier.
# ponytail: health-delta only; shield damage isn't amplified (shields strip fast anyway).
damage_mult = SliderOption(
    "Damage Multiplier (%)", 100, 100, 300, step=25,
    description="Scales the damage you deal to enemies. 100 = normal, 200 = x2, 300 = x3.",
)
hp_before: dict[str, float] = {}  # target -> health right before the hit we're amplifying


@hook("WillowGame.WillowAIPawn:TakeDamage")
@hook("WillowGame.WillowVehicle:TakeDamage")
def damage_pre(obj, args, _ret, _func):
    if damage_mult.value <= 100:
        return
    pc = get_pc(possibly_loading=True)
    instigator = args.InstigatedBy
    if pc is None or instigator != pc or ENGINE.GetCurrentWorldInfo().Game.IsFriendlyFire(obj, instigator.Pawn):
        return
    hp_before[str(obj)] = obj.GetHealth()


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowVehicle:TakeDamage", Type.POST_UNCONDITIONAL)
def damage_post(obj, _args, _ret, _func):
    before = hp_before.pop(str(obj), None)
    if before is None:
        return
    now = obj.GetHealth()
    dealt = before - now
    if dealt <= 0:  # landed on shield only, missed, or healed
        return
    obj.SetHealth(max(0.0, now - dealt * (damage_mult.value / 100 - 1)))


# --- Always crit -------------------------------------------------------------
# A crit is the victim's call: when a shot lands, the game checks the hit bone's HitRegion and,
# if that region's bCriticalHit is set, applies the real crit (yellow number + on-crit skill
# procs). So "always crit" turns bCriticalHit on for every hit region. The flag name and the
# GD_*.HitRegions.HitRegion_* layout come from the "Saturn Crit Spots" BLCM mod. New regions
# load per map, so we re-apply on a throttled tick.
# ponytail: flips every hit region, players' included if any exist; if enemies start critting
# you, we'd filter those, but player crit regions generally aren't a thing.
# Guessed class names all failed in game (2026-12-09), so instead we find every class whose
# default object has a bCriticalHit property (classes all load at startup), once, and flip
# every instance of those.
crit_classes: list[str] | None = None  # found on first use
crit_regions: dict[str, bool] = {}  # region -> original bCriticalHit, for revert
crit_ticks = 0

always_crit = BoolOption(
    "Always Crit", False,
    description="Turns every hit region into a crit spot, so every hit is a real critical.",
)


def discover_crit_classes() -> list[str]:
    """Names of every class whose default object carries a bCriticalHit property."""
    found = []
    for cls in unrealsdk.find_all("Class", exact=False):
        try:
            cdo = cls.ClassDefaultObject
            if cdo is not None and hasattr(cdo, "bCriticalHit"):
                found.append(str(cls.Name))
        except Exception:
            continue
    return found


def find_crit_regions() -> list:
    """Every live object of a class that has bCriticalHit (class defaults skipped)."""
    global crit_classes
    if crit_classes is None:
        crit_classes = discover_crit_classes()
        unrealsdk.logging.info(f"[Trainer] classes with bCriticalHit: {crit_classes or 'none'}")
    regions = []
    for name in crit_classes:
        try:
            regions += [r for r in unrealsdk.find_all(name, exact=False) if not str(r.Name).startswith("Default__")]
        except Exception as ex:
            unrealsdk.logging.warning(f"[Trainer] could not list {name}: {ex!r}")
    return regions


def apply_always_crit(on: bool) -> int:
    count = 0
    for region in find_crit_regions():
        key = str(region)
        if on:
            crit_regions.setdefault(key, region.bCriticalHit)
            region.bCriticalHit = True
            count += 1
        elif key in crit_regions:
            region.bCriticalHit = crit_regions.pop(key)
    return count


def on_crit_change(_opt, new_value: bool) -> None:
    count = apply_always_crit(new_value)
    if new_value:
        hud(f"Always Crit: {count} crit regions" if count else "Always Crit: no regions yet")


always_crit.set_on_change(on_crit_change)


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def crit_tick(_pc, _args, _ret, _func) -> None:
    global crit_ticks
    if not always_crit.value:
        return
    crit_ticks += 1
    if crit_ticks % 120 == 0:  # ~2s at 60fps: regions of newly loaded enemies
        apply_always_crit(True)


# --- Hold to fire ------------------------------------------------------------
# WillowWeapon.AutomaticBurstCount is the shots per trigger pull: semi-auto pistols read 1,
# full-auto guns 0 (confirmed 2026-12-09). Setting the held gun to 0 makes it fire while held.
hold_to_fire = BoolOption(
    "Hold to Fire", False, description="Semi-auto guns keep firing while you hold the trigger."
)
BURST_FIELD = "AutomaticBurstCount"
auto_guns: dict[str, tuple[WeakPointer, int]] = {}  # gun -> (gun, original value)


def restore_guns() -> None:
    for gun_ptr, original in auto_guns.values():
        if (gun := gun_ptr()) is not None:
            setattr(gun, BURST_FIELD, original)
    auto_guns.clear()


hold_to_fire.set_on_change(lambda _opt, on: None if on or hit_aura.value else restore_guns())


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def hold_to_fire_tick(pc, _args, _ret, _func) -> None:
    if not (hold_to_fire.value or hit_aura.value) or pc.Pawn is None:  # the aura holds the trigger too
        return
    gun = pc.Pawn.Weapon
    if gun is None or not hasattr(gun, BURST_FIELD):
        return
    key = str(gun)
    if key not in auto_guns:
        auto_guns[key] = (WeakPointer(gun), getattr(gun, BURST_FIELD))
    if getattr(gun, BURST_FIELD) != 0:
        setattr(gun, BURST_FIELD, 0)


# --- Backpack size -----------------------------------------------------------
# The backpack's slot count is the inventory manager's InventorySlotMax_Misc (what SDUs raise).
# Not yet confirmed in game: the original value is logged once, or similar-named properties if
# this one doesn't exist. Re-applied every ~second because SDUs/loading can recompute it.
# ponytail: turning it back off with more items than the normal size is left to the game; it
# keeps them, you just can't pick up more until you're under the limit.
backpack_slots = SliderOption(
    "Backpack Slots", 0, 0, 200, step=10,
    description="Backpack size. 0 = the game's normal size.",
)
BACKPACK_FIELD = "InventorySlotMax_Misc"
backpack_original: dict[str, int] = {}  # inventory manager -> its size before we touched it
backpack_ticks = 0
backpack_logged = False


def restore_backpack() -> None:
    pc = get_pc(possibly_loading=True)
    inv = pc.GetPawnInventoryManager() if pc is not None and pc.Pawn is not None else None
    if inv is not None and (orig := backpack_original.get(str(inv))) is not None:
        setattr(inv, BACKPACK_FIELD, orig)
    backpack_original.clear()


backpack_slots.set_on_change(lambda _opt, value: restore_backpack() if value == 0 else None)


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def backpack_tick(pc, _args, _ret, _func) -> None:
    global backpack_ticks, backpack_logged
    if backpack_slots.value == 0 or pc.Pawn is None:
        return
    backpack_ticks += 1
    if backpack_ticks % 60:
        return
    inv = pc.GetPawnInventoryManager()
    if inv is None:
        return
    if not hasattr(inv, BACKPACK_FIELD):
        if not backpack_logged:
            backpack_logged = True
            try:
                names = [str(p.Name) for p in inv.Class._properties()
                         if any(w in str(p.Name).lower() for w in ("slot", "max", "backpack"))]
            except Exception as ex:
                names = [repr(ex)]
            unrealsdk.logging.warning(f"[Trainer] no {BACKPACK_FIELD} on {inv.Class.Name}; similar: {names}")
        return
    key = str(inv)
    if key not in backpack_original:
        backpack_original[key] = getattr(inv, BACKPACK_FIELD)
        unrealsdk.logging.info(f"[Trainer] backpack {BACKPACK_FIELD} was {backpack_original[key]}, now {backpack_slots.value}")
    if getattr(inv, BACKPACK_FIELD) != backpack_slots.value:
        setattr(inv, BACKPACK_FIELD, backpack_slots.value)


# --- Run speed / jump height -------------------------------------------------
# Multiply the pawn's own speed/jump off a baseline captured before we touch it, re-applied
# every tick because the game keeps resetting these. ponytail: baseline captured once per
# pawn; speed from gear/skills gained after capture is ignored until the next map or pawn.
run_speed = SliderOption(
    "Run Speed (%)", 100, 100, 300, step=25,
    description="Movement speed. 100 = normal, 200 = x2, 300 = x3.",
)
jump_height = SliderOption(
    "Jump Height (%)", 100, 100, 300, step=25,
    description="Jump height. 100 = normal, 200 = twice as high, 300 = three times.",
)
MOVE_FIELDS = ("GroundSpeed", "AirSpeed", "JumpZ")
# pawn -> original (ground, air, jump). Kept on `sys` so it survives `rlm trainer`: the pawn keeps
# its boosted values across a reload, and re-capturing then would record the boost as "normal"
# (2026-12-10: 100% jump still went sky-high). The pawn's template JumpZ is far below the real one.
move_base: dict[str, tuple[float, ...]] = vars(sys).setdefault("_trainer_move_base", {})
move_warned = False


def read_move(pawn) -> tuple[float, ...]:
    values = tuple(getattr(pawn, f, 0.0) for f in MOVE_FIELDS)
    unrealsdk.logging.info(f"[Trainer] normal movement {dict(zip(MOVE_FIELDS, values))}")
    return values


def write_move(pawn, values) -> None:
    global move_warned
    try:
        for field, value in zip(MOVE_FIELDS, values):
            if value and hasattr(pawn, field):  # skip fields the pawn doesn't expose
                setattr(pawn, field, value)
    except Exception as ex:
        if not move_warned:  # once, not every frame
            move_warned = True
            unrealsdk.logging.warning(f"[Trainer] could not set movement: {ex!r}")


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def movement_tick(pc, _args, _ret, _func) -> None:
    pawn = pc.Pawn
    if pawn is None:
        return
    key = str(pawn)
    # Height grows with the square of take-off speed (JumpZ), so sqrt makes the % the real height.
    speed_f, jump_f = run_speed.value / 100, math.sqrt(jump_height.value / 100)
    if speed_f == 1 and jump_f == 1:
        base = move_base.pop(key, None)
        if base is not None:  # just switched off: hand the pawn its real values back
            write_move(pawn, base)
        return
    base = move_base.get(key)
    if base is None:
        base = move_base[key] = read_move(pawn)
    write_move(pawn, (base[0] * speed_f, base[1] * speed_f, base[2] * jump_f))


def restore_movement() -> None:
    pc = get_pc(possibly_loading=True)
    pawn = pc.Pawn if pc is not None else None
    if pawn is not None and (base := move_base.get(str(pawn))) is not None:
        write_move(pawn, base)
    move_base.clear()


# --- Hit Aura ----------------------------------------------------------------
# Enemies that come within the radius get shot with the gun in your hands, no button needed.
# Every few ticks we pick the nearest live enemy and hold the trigger; the AddSpread hook
# (in the spread section) points each shot at it while your camera stays put. Real shots, so
# element, crits, splash, fire rate, reloads and ammo all still apply.
# Semi-auto guns are made to fire while held, same as Hold to Fire. Confirmed in game 2026-12-10.
hit_aura = BoolOption(
    "Hit Aura", False,
    description="Auto-shoots the nearest enemy within the radius with the gun you're holding. "
    "Also on Numpad 3.",
)
aura_radius = SliderOption("Hit Aura Radius (m)", 15, 5, 50, step=5, description="How close an enemy must be.")
aura_ptr = WeakPointer()  # current target
aura_firing = False  # we're the ones holding the trigger
aura_ticks = 0
aura_logged = False


def tuple_of(v) -> tuple[float, float, float]:
    return (v.X, v.Y, v.Z)


def aim_rotation(start, target) -> tuple[int, int]:
    """(pitch, yaw) in Unreal rotator units (65536 = full turn) to look from start at target."""
    dx, dy, dz = (t - s for t, s in zip(target, start))
    to_units = 32768 / math.pi
    return round(math.atan2(dz, math.hypot(dx, dy)) * to_units), round(math.atan2(dy, dx) * to_units)


def aura_target():
    global aura_logged
    target = aura_ptr() if hit_aura.value else None
    if target is not None and not aura_logged:
        aura_logged = True
        unrealsdk.logging.info(f"[Trainer] hit aura aiming at {target.Name}")
    return target


def aura_log(msg: str) -> None:
    if msg not in aura_steps_logged:  # each step once, to find where a crash happens
        aura_steps_logged.add(msg)
        unrealsdk.logging.info(f"[Trainer] hit aura: {msg}")


aura_steps_logged: set[str] = set()


def world_pawns():
    # The level's own linked list of spawned pawns. NOT find_all: that also returns archetype
    # templates that live in no level, and calling native functions on those crashed the game.
    pawn = ENGINE.GetCurrentWorldInfo().PawnList
    while pawn is not None:
        yield pawn
        pawn = pawn.NextPawn


# Walls: the real bullets are the line-of-sight test. No engine visibility check works from the
# SDK here (2026-12-10, tested at a wall, the sky and an enemy in plain view): Trace (every flag,
# extent and caller) returns no actor and a (0,0,0) hit; FastTrace, LineOfSightTo (even on
# yourself) and CanSeeByPoints always return False. The game's own auto-aim does see targets
# (AutoAimStrategy.InstantaneousTarget), but only the one under the crosshair. So if a target takes no damage from us for AURA_GIVE_UP seconds, something is in
# the way: skip it for AURA_BLOCK_FOR seconds and shoot the next one.
# ponytail: a reload longer than AURA_GIVE_UP also benches a visible target for a few seconds.
AURA_GIVE_UP = 1.5
AURA_BLOCK_FOR = 3.0
aura_key = ""  # target we're shooting
aura_since = 0.0  # when we started on it, or its last hit from us
aura_blocked: dict[str, float] = {}  # target -> time it may be tried again


def find_aura_target(pc):
    me = pc.Pawn
    friendly = ENGINE.GetCurrentWorldInfo().Game.IsFriendlyFire
    here = tuple_of(me.Location)
    now = time.monotonic()
    best, best_dist = None, aura_radius.value * 100  # ~1 unit = 1 cm, as in Treasure Radar
    for pawn in world_pawns():
        if pawn == me or pawn.bDeleteMe or not hasattr(pawn, "GetHealth") or pawn.GetHealth() <= 0:
            continue
        dist = math.dist(here, tuple_of(pawn.Location))
        if dist < best_dist and aura_blocked.get(str(pawn), 0) <= now and not friendly(pawn, me):
            best, best_dist = pawn, dist
    return best


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowVehicle:TakeDamage", Type.POST_UNCONDITIONAL)
def aura_hit(obj, args, _ret, _func) -> None:
    global aura_since
    if hit_aura.value and aura_key and str(obj) == aura_key and args.InstigatedBy == get_pc():
        aura_since = time.monotonic()


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def aura_tick(pc, _args, _ret, _func) -> None:
    global aura_ticks, aura_firing, aura_key, aura_since
    if not hit_aura.value or pc.Pawn is None:
        return
    aura_ticks += 1
    if aura_ticks % 6:  # ~10 scans a second
        return
    try:
        target = find_aura_target(pc)
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] hit aura scan failed: {ex!r}")
        hit_aura.value = False
        return
    now = time.monotonic()
    for key in [k for k, until in aura_blocked.items() if until <= now]:
        del aura_blocked[key]
    if target is not None:
        key = str(target)
        if key != aura_key:
            aura_key, aura_since = key, now
        elif now - aura_since > AURA_GIVE_UP:
            aura_blocked[key] = now + AURA_BLOCK_FOR
            aura_key = ""
            aura_log(f"{target.Class.Name} took no damage, likely behind a wall: skipping it for a bit")
            target = None  # the next scan picks someone else
    aura_ptr.replace(target)
    if target is not None:
        # ponytail: re-pressed every scan so firing resumes after a reload; if that stutters
        # full-auto guns, press only on the first scan and after reloads.
        pc.StartFire(0)
        aura_firing = True
    elif aura_firing:
        pc.StopFire(0)
        aura_firing = False


def aura_off() -> None:
    global aura_firing, aura_key
    aura_ptr.replace(None)
    aura_key = ""
    aura_blocked.clear()
    pc = get_pc(possibly_loading=True)
    if aura_firing and pc is not None:
        pc.StopFire(0)
    aura_firing = False
    if not hold_to_fire.value:
        restore_guns()


hit_aura.set_on_change(lambda _opt, on: None if on else aura_off())


@keybind("Toggle Hit Aura", "NumPadThree")
def aura_key() -> None:
    hit_aura.value = not hit_aura.value
    hud(f"Hit Aura {'ON' if hit_aura.value else 'OFF'}")


# --- Mod ---------------------------------------------------------------------
def on_enable() -> None:
    if always_crit.value:
        apply_always_crit(True)
    try:
        apply_allegiance()
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] could not set passive enemies: {ex!r}")


def on_disable() -> None:
    restore_pools()
    restore_movement()
    restore_guns()
    restore_backpack()
    aura_off()
    apply_always_crit(False)
    try:
        apply_allegiance(value=OFF)
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] could not reset passive enemies: {ex!r}")


build_mod(
    name="Trainer",
    description="Offline cheats: god mode, infinite ammo, no reload, damage multiplier, always crit, "
    "run/jump boost, instant cooldown, one-shot kills, free shops, passive enemies, ghost mode, hit aura and more.",
    auto_enable=True,  # safe: every cheat defaults to Off
    options=[
        GroupedOption("Cheats", [
            god_mode, infinite_ammo, no_recoil, no_spread, instant_cooldown,
            damage_mult, always_crit, hold_to_fire, backpack_slots, one_shot, free_shops, passive_enemies,
        ]),
        GroupedOption("Hit Aura", [hit_aura, aura_radius]),
        GroupedOption("Movement", [run_speed, jump_height]),
        GroupedOption("Ghost", [toggle_ghost, ghost_speed]),
        GroupedOption("Actions", [
            kill_all, level_up, add_op_level, revive_self, reset_shops, suicide,
            tp_fast_travel, tp_level_transition,
        ]),
    ],
    keybinds=[ghost_key, aura_key],
)
