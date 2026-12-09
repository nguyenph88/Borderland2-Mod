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


# --- Mod ---------------------------------------------------------------------
def on_enable() -> None:
    try:
        apply_allegiance()
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] could not set passive enemies: {ex!r}")


def on_disable() -> None:
    restore_pools()
    try:
        apply_allegiance(value=OFF)
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] could not reset passive enemies: {ex!r}")


build_mod(
    name="Trainer",
    description="Offline cheats: god mode, infinite ammo, no reload, instant cooldown, one-shot kills, "
    "free shops, passive enemies, ghost mode and more.",
    auto_enable=True,  # safe: every cheat defaults to Off
    options=[
        GroupedOption("Cheats", [
            god_mode, infinite_ammo, no_recoil, no_spread, instant_cooldown, one_shot, free_shops, passive_enemies,
        ]),
        GroupedOption("Ghost", [toggle_ghost, ghost_speed]),
        GroupedOption("Actions", [
            kill_all, level_up, add_op_level, revive_self, reset_shops, suicide,
            tp_fast_travel, tp_level_transition,
        ]),
    ],
)
