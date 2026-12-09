"""Trainer: offline cheats, all controlled from Mods > Trainer (no hotkeys).

Rewritten from apple1417's "Apple's Borderlands Cheats"
(github.com/apple1417/willow2-sdk-mods), used as a reference for which game
functions to hook. Every hook is always on while the mod is enabled and checks its
option, so turning an option off takes effect immediately.

Derived from GPL-3.0 code, so this folder is licensed GPL-3.0 (see LICENSE here),
unlike the rest of the repo.
"""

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
    # Skip the weapon's own cone, for our guns only (enemies use this too).
    if no_spread.value and obj.Owner is not None and obj.Owner == my_pawn():
        return Block, args.BaseAim
    return None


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


@ButtonOption("Toggle Ghost Mode", description="Fly through walls. Press again to land where you are.")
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
        hud(f"Always Crit: {count} crit regions" if count else "Always Crit: no regions yet (auto-logging)")


always_crit.set_on_change(on_crit_change)
crit_diagnosed = False


def log_crit_diagnosis() -> None:
    """Dump hit-region class names to unrealsdk.log so the right class can be wired in offline."""
    log = unrealsdk.logging
    log.info("[Trainer] --- crit region diagnosis ---")
    classes = discover_crit_classes()
    log.info(f"[Trainer] classes with bCriticalHit: {classes or 'none'}")
    for name in classes:
        objs = [o for o in unrealsdk.find_all(name, exact=False) if not str(o.Name).startswith("Default__")]
        log.info(f"[Trainer] {name}: {len(objs)} live objects, e.g. {[str(o) for o in objs[:3]]}")
    # If no class has the flag as a property, it lives in a struct; list likely-named classes.
    if not classes:
        named = sorted(
            str(c.Name) for c in unrealsdk.find_all("Class", exact=False)
            if any(w in str(c.Name).lower() for w in ("hitregion", "critical", "bodypart", "hitzone"))
        )
        log.info(f"[Trainer] classes named like hit regions: {named or 'none'}")


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def crit_tick(_pc, _args, _ret, _func) -> None:
    global crit_ticks, crit_diagnosed
    if not always_crit.value:
        return
    crit_ticks += 1
    if crit_ticks % 120 != 0:  # ~2s at 60fps
        return
    if apply_always_crit(True) == 0 and not crit_diagnosed:
        crit_diagnosed = True  # once per session: find the real class and log it for me to read
        log_crit_diagnosis()


hit_stats = [0, 0]  # [hits, crits] while Always Crit is on, for the log


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.POST)
def crit_log_hit(obj, args, _ret, _func) -> None:
    # Debug: crit rate by the game's own crit flag, to unrealsdk.log, one line per 50 hits
    # (plus any non-crit hit, with the enemy class, since those are the interesting ones).
    if not always_crit.value or args.InstigatedBy != get_pc(possibly_loading=True):
        return
    crit = bool(getattr(obj, "bWasLastDamageACriticalHit", False))
    hit_stats[0] += 1
    hit_stats[1] += crit
    if not crit or hit_stats[0] % 50 == 0:
        unrealsdk.logging.info(
            f"[Trainer] hit {obj.Class.Name} crit={crit} ({hit_stats[1]}/{hit_stats[0]} crits so far)"
        )




# --- Hold to fire ------------------------------------------------------------
# Semi-auto guns (most pistols) fire once per click. Our guess (not confirmed in game yet):
# WillowWeapon.AutomaticBurstCount is the shots-per-trigger-pull, and 0 means "keep firing
# while held". Each gun's original value is logged once, so unrealsdk.log shows whether
# full-auto guns really read 0; a gun without the property logs its burst/auto-like property
# names instead.
hold_to_fire = BoolOption(
    "Hold to Fire", False, description="Semi-auto guns keep firing while you hold the trigger."
)
BURST_FIELD = "AutomaticBurstCount"
auto_guns: dict[str, tuple[WeakPointer, int]] = {}  # gun -> (gun, original value)
guns_logged: set[str] = set()


def log_gun(gun) -> None:
    key = str(gun)
    if key in guns_logged:
        return
    guns_logged.add(key)
    if hasattr(gun, BURST_FIELD):
        unrealsdk.logging.info(f"[Trainer] gun {gun.Name}: {BURST_FIELD}={getattr(gun, BURST_FIELD)}")
        return
    try:
        names = [str(p.Name) for p in gun.Class._properties()
                 if any(w in str(p.Name).lower() for w in ("burst", "auto", "semi", "firemode"))]
    except Exception as ex:
        names = [repr(ex)]
    unrealsdk.logging.info(f"[Trainer] gun {gun.Name} has no {BURST_FIELD}; similar: {names}")


def restore_guns() -> None:
    for gun_ptr, original in auto_guns.values():
        if (gun := gun_ptr()) is not None:
            setattr(gun, BURST_FIELD, original)
    auto_guns.clear()


hold_to_fire.set_on_change(lambda _opt, on: None if on else restore_guns())


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def hold_to_fire_tick(pc, _args, _ret, _func) -> None:
    if not hold_to_fire.value or pc.Pawn is None:
        return
    gun = pc.Pawn.Weapon
    if gun is None:
        return
    log_gun(gun)
    if not hasattr(gun, BURST_FIELD):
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
    description="Jump power. 100 = normal, 200 = x2, 300 = x3.",
)
MOVE_FIELDS = ("GroundSpeed", "AirSpeed", "JumpZ")
move_base: dict[str, tuple[float, ...]] = {}  # pawn -> original (ground, air, jump)
move_warned = False


def read_move(pawn) -> tuple[float, ...]:
    return tuple(getattr(pawn, f, 0.0) for f in MOVE_FIELDS)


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
    speed_f, jump_f = run_speed.value / 100, jump_height.value / 100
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
    apply_always_crit(False)
    try:
        apply_allegiance(value=OFF)
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] could not reset passive enemies: {ex!r}")


build_mod(
    name="Trainer",
    description="Offline cheats: god mode, infinite ammo, no reload, damage multiplier, always crit, "
    "run/jump boost, instant cooldown, one-shot kills, free shops, passive enemies, ghost mode and more.",
    auto_enable=True,  # safe: every cheat defaults to Off
    options=[
        GroupedOption("Cheats", [
            god_mode, infinite_ammo, no_recoil, no_spread, instant_cooldown,
            damage_mult, always_crit, hold_to_fire, backpack_slots, one_shot, free_shops, passive_enemies,
        ]),
        GroupedOption("Movement", [run_speed, jump_height]),
        GroupedOption("Ghost", [toggle_ghost, ghost_speed]),
        GroupedOption("Actions", [
            kill_all, level_up, add_op_level, revive_self, reset_shops, suicide,
            tp_fast_travel, tp_level_transition,
        ]),
    ],
)
