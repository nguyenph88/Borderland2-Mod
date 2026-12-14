"""Trainer: offline cheats, controlled from Mods > Trainer (Numpad 2 toggles ghost mode).

Rewritten from apple1417's "Apple's Borderlands Cheats"
(github.com/apple1417/willow2-sdk-mods), used as a reference for which game
functions to hook. Every hook is always on while the mod is enabled and checks its
option, so turning an option off takes effect immediately.

Derived from GPL-3.0 code, so this folder is licensed GPL-3.0 (see LICENSE here),
unlike the rest of the repo.
"""

import math
import sys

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


# --- Quest teleport ----------------------------------------------------------
# The selected quest is MissionTracker.ActiveMission; its markers (see quest_markers) only exist
# for the current map. The quest's map is MissionDefinition.TravelStation (its turn-in map is
# TurnInStation), both FastTravelStationDefinitions (found by probing in game 2026-12-14). Cross-map
# travel is ServerTeleportPlayerToStation(<definition>), as other SDK mods do.
quest_marker_index = -1


def active_mission():
    return get_pc().WorldInfo.GRI.MissionTracker.ActiveMission


def ready_to_turn_in(mission) -> bool:
    # GetMissionStatus returns a plain int (3 for a quest ready to hand in, seen 2026-12-14).
    try:
        status = get_pc().WorldInfo.GRI.MissionTracker.GetMissionStatus(mission)
        ms = unrealsdk.find_enum("EMissionStatus")
        return status in (ms.MS_RequiredObjectivesComplete, ms.MS_ReadyToTurnIn)
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] quest status unknown: {ex!r}")
        return False


def ends_mission(npc, mission) -> bool:
    # ponytail: struct field names (MissionDirectives[].MissionDefinition / bEndsMission) are from
    # BL2 data dumps, not yet seen here; a missing bEndsMission counts as "yes".
    directives = getattr(getattr(npc, "MissionDirectives", None), "MissionDirectives", None) or []
    return any(getattr(d, "MissionDefinition", None) == mission and getattr(d, "bEndsMission", True)
               for d in directives)


def quest_markers(mission) -> list[tuple[str, object]]:
    """(label, location) of every marker of this quest in the current map.

    First choice is what the HUD draws (hud_waypoints). Fallbacks, from the tracker (seen in game
    2026-12-14): MissionDirectors' MissionDirectives = quest NPCs with
    the quest you can hand in to them (the turn-in marker), MissionWaypoints = waypoint components on
    objects, and WillowWaypoint actors linked to an objective.
    """
    tracker = get_pc().WorldInfo.GRI.MissionTracker
    hud_points = hud_waypoints()
    if hud_points or hud_transition:  # the HUD knows: trust it over the lists below
        return hud_points
    if ready_to_turn_in(mission):  # not WillowWaypoints: old objective markers would pull you back
        # IconHelper_Directors' ActionableMissionDefinition was None for Dr. Zed (2026-12-14), so
        # read each quest NPC's MissionDirectives (the quests it starts/ends) instead.
        npcs = [(f"turn in: {npc.Name}", npc.Location) for npc in tracker.MissionDirectors
                if npc is not None and ends_mission(npc, mission)]
        if npcs:
            return npcs
        # Hammerlock (M_Ep2b_Henchman, 2026-12-14) was neither a listed director nor a loaded pawn:
        # only the HUD waypoints above can find such a turn-in.
        return []
    found = []
    owners = waypoint_owners(mission)
    # A marker on a map exit is the game's signpost "the quest is in another map" (seen 2026-12-14:
    # Sanctuary's exit to Three Horns plus Hammerlock). Then every marker here is a signpost.
    if signpost_exits(owners):
        return []
    found += [(o.Name, o.Location) for o in owners]
    current = current_objectives(mission)
    for wp in unrealsdk.find_all("WillowWaypoint", exact=False):
        objective = getattr(getattr(wp, "WaypointInfo", None), "LinkedObjective", None)
        if objective is not None and objective.Outer == mission and (current is None or objective in current):
            found.append((objective.Name, wp.Location))
    return found


hud_transition: list = []  # exit actors the HUD marks as "go through here" (bCanTransition)


def hud_waypoints() -> list[tuple[str, object]]:
    """What the HUD is drawing right now: GRI.ActiveWaypoints (found 2026-12-14), a fixed array of
    {WaypointLocation, WaypointActor, WaypointObjective, bCanTransition}; unused slots are zeros.
    Transition entries (marker on a map exit) go to hud_transition instead, so the caller travels.
    """
    points = []
    hud_transition.clear()
    for wp in get_pc().WorldInfo.GRI.ActiveWaypoints:
        actor, loc = wp.WaypointActor, wp.WaypointLocation
        if actor is None and loc.X == loc.Y == loc.Z == 0:
            continue
        objective = wp.WaypointObjective
        unrealsdk.logging.info(f"[Trainer] HUD waypoint {actor.Name if actor else None} "
                               f"{objective.Name if objective else None} transition={wp.bCanTransition} "
                               f"at {loc.X:.0f},{loc.Y:.0f},{loc.Z:.0f}")
        # bCanTransition isn't "map exit": Hammerlock's turn-in marker (a WillowInteractiveObject)
        # had it too (2026-12-14). Only a travel station is an exit.
        if actor is not None and "TravelStation" in str(actor.Class.Name):
            hud_transition.append(actor)
            continue
        points.append((f"HUD {objective.Name if objective else actor.Name if actor else 'marker'}",
                       actor.Location if actor is not None else loc))
    if not points and not hud_transition:
        unrealsdk.logging.info("[Trainer] HUD has no active waypoints")
    return [] if hud_transition else points


def waypoint_owners(mission) -> list:
    tracker = get_pc().WorldInfo.GRI.MissionTracker
    return [comp.Owner for entry in tracker.MissionWaypoints if entry.Mission == mission
            for comp in entry.Waypoints if comp is not None and comp.Owner is not None]


def signpost_exits(owners) -> list:
    return [o for o in owners if "TravelStation" in str(o.Class.Name)]


def exit_destination(exit_actor):
    """The station on the far side of a map exit. ponytail: field name guessed, logged if wrong."""
    travel_def = exit_actor.TravelDefinition
    for name in ("DestinationStationDefinition", "DestinationStation"):
        if (dest := getattr(travel_def, name, None)) is not None:
            return dest
    unrealsdk.logging.warning(f"[Trainer] no destination field on {travel_def}: "
                              f"{[str(p.Name) for p in travel_def.Class._properties()]}")
    return None


def current_objectives(mission) -> list | None:
    """Objectives of the quest's current step; None if unknown (then nothing is filtered).

    Every objective's WillowWaypoint sits in the map, finished and future ones too (2026-12-14:
    a Southern Shelf quest jumped to ObtainShield). ponytail: MissionList[].MissionDef /
    ActiveObjectiveSet / ObjectiveDefinitions are BL2 field names not yet seen here; the log line
    below shows whether they resolved.
    """
    try:
        for status in get_pc().WorldInfo.GRI.MissionTracker.MissionList:
            if status.MissionDef == mission:
                objectives = list(status.ActiveObjectiveSet.ObjectiveDefinitions)
                unrealsdk.logging.info(f"[Trainer] {mission.Name} current objectives "
                                       f"{[o.Name for o in objectives if o is not None]}")
                return objectives
    except Exception as ex:
        unrealsdk.logging.warning(f"[Trainer] current objectives unknown: {ex!r}")
    return None


def jump_to_marker(mission) -> bool:
    global quest_marker_index
    markers = quest_markers(mission)
    if not markers:
        return False
    quest_marker_index = (quest_marker_index + 1) % len(markers)
    label, loc = markers[quest_marker_index]
    pc = get_pc()
    # Land beside it, not inside the NPC/object. ponytail: fixed offset, can clip a wall.
    pc.NoFailSetPawnLocation(pc.Pawn, unrealsdk.make_struct("Vector", X=loc.X + 120, Y=loc.Y, Z=loc.Z + 100))
    unrealsdk.logging.info(f"[Trainer] quest marker {quest_marker_index + 1}/{len(markers)}: "
                           f"{label} at {loc.X:.0f},{loc.Y:.0f},{loc.Z:.0f}")
    hud(f"Quest marker {quest_marker_index + 1}/{len(markers)}")
    return True


def quest_station(mission):
    if ready_to_turn_in(mission):
        return mission.TurnInStation or mission.TravelStation, "turn-in"
    return mission.TravelStation, "quest"


@ButtonOption("Teleport: Quest", description="Go to the selected quest's marker (or its turn-in NPC). "
              "If it's in another map, travel there first, even one you haven't found. "
              "Press again for the quest's next marker.")
def tp_quest(_) -> None:
    mission = active_mission()
    if mission is None:
        hud("No quest selected")
        return
    if jump_to_marker(mission):  # a marker in this map means we're already in the right place
        return
    station, kind = quest_station(mission)
    here = station is not None and any(s.TravelDefinition == station for s in unrealsdk.find_all("FastTravelStation"))
    if station is not None and not here:
        travel(mission, station, kind)
        return
    # We're in the quest's main map but its step is next door (only an exit is signposted), e.g.
    # Southern Shelf vs Southern Shelf Bay: go through that exit.
    exits = list(hud_transition) or signpost_exits(waypoint_owners(mission))
    dest = exit_destination(exits[0]) if exits else None
    if dest is not None:
        travel(mission, dest, f"exit {exits[0].Name} ->")
        return
    hud("No quest marker in this map")
    unrealsdk.logging.info(f"[Trainer] {mission.Name}: no marker here ({kind}, station "
                           f"{station.Name if station else None}, here={here}, exits={len(exits)})")


def travel(mission, station, kind: str) -> None:
    pc = get_pc()
    unrealsdk.logging.info(f"[Trainer] quest map: {mission.Name} -> {kind} station {station.Name}")
    arrival.update(mission=mission, start=str(pc.WorldInfo.GetMapName(True)), ticks=0)
    pc.ServerTeleportPlayerToStation(station)


# After a quest-map trip, jump on to the quest marker once the new map's markers exist.
# ponytail: polls every ~0.5 s for ~10 s after the map changes, then gives up.
arrival: dict = {}


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def quest_arrival_tick(pc, _args, _ret, _func) -> None:
    global quest_marker_index
    if not arrival or pc.Pawn is None or str(pc.WorldInfo.GetMapName(True)) == arrival["start"]:
        return
    arrival["ticks"] += 1
    if arrival["ticks"] % 30:
        return
    mission = arrival["mission"]
    quest_marker_index = -1
    if jump_to_marker(mission):
        arrival.clear()
    elif arrival["ticks"] >= 600:
        arrival.clear()
        hud("No quest marker in this map")
        unrealsdk.logging.info(f"[Trainer] no marker for {mission.Name} after arriving")


@keybind("Teleport: Quest", "NumPadFive")
def quest_key() -> None:
    tp_quest.on_press(tp_quest)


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


hold_to_fire.set_on_change(lambda _opt, on: None if on else restore_guns())


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def hold_to_fire_tick(pc, _args, _ret, _func) -> None:
    if not hold_to_fire.value or pc.Pawn is None:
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
    "Run Speed (%)", 100, 100, 500, step=25,
    description="Movement speed. 100 = normal, 200 = x2, 300 = x3. Numpad +/- change it by 100.",
)


def bump_speed(delta: int) -> None:
    run_speed.value = max(run_speed.min_value, min(run_speed.max_value, run_speed.value + delta))
    hud(f"Run Speed {run_speed.value:g}%")


@keybind("Run Speed +100", "Add")  # Unreal's name for numpad +
def speed_up() -> None:
    bump_speed(100)


@keybind("Run Speed -100", "Subtract")  # numpad -
def speed_down() -> None:
    bump_speed(-100)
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
            tp_fast_travel, tp_level_transition, tp_quest,
        ]),
    ],
    keybinds=[ghost_key, speed_up, speed_down, quest_key],
)
