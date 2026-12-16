"""Hit Aura 2: every enemy within the radius takes a hit from the gun in your hands, every pulse,
without you firing, plus the gun's element (burn, shock, ...). F4 toggles it.

No bullets: each pulse calls the enemy's TakeDamage directly with your gun as the damage causer,
you as the instigator (so kills give XP) and the bullet damage source. Unlike Hit Aura 1 this
hits through walls and uses no ammo.

All confirmed in game 2026-12-10:
- TakeDamage directly works with WillowDmgSource_Bullet inside prevent_hooking_direct_calls()
  (WillowDmgSource_Melee hung the game, per other mods).
- pawns that die leave WorldInfo.PawnList mid-walk, so targets are collected first.
- one shot = InstantHitDamage x ProjectilesPerShot (a 9-pellet shotgun: 19.6 x 9).
- TakeDamage carries no element. StatusEffectComp.ApplyStatusEffect with the gun's
  InstantHitDamageTypeDefinitions[0].StatusEffect does (fire gun: enemy got STATUS_EFFECT_Ignite
  and visibly burned). CheatApplyStatusEffect runs but does nothing in the shipping game.
"""

import math
import time

import unrealsdk
from mods_base import ENGINE, SliderOption, build_mod, hook, keybind
from ui_utils import show_hud_message
from unrealsdk.hooks import Type, prevent_hooking_direct_calls

__version__ = "1.0"
__author__ = "Peter Nguyen"

radius = SliderOption("Radius (m)", 10, 5, 50, step=5, description="How close an enemy must be.")
interval = SliderOption(
    "Pulse Every (ms)", 500, 100, 2000, step=100,
    description="Time between hits. Each pulse hits every enemy in range once.",
)
power = SliderOption("Damage (%)", 100, 10, 500, step=10, description="Each hit's damage, as a percent of one shot.")
resume_delay = SliderOption(
    "Resume Delay (ms)", 1500, 0, 5000, step=250,
    description="After a cutscene or loading screen, wait this long before hitting again, so bosses "
    "and spawns finish setting up.",
)
active = True  # the mod's whole point is to just run; F4 pauses it
last_pulse = 0.0
quiet_until = 0.0  # no pulses before this time; pushed forward while a cutscene/load is on


def log_once(msg: str, _seen: set[str] = set()) -> None:  # noqa: B006 - the shared set is the point
    if msg not in _seen:
        _seen.add(msg)
        unrealsdk.logging.info(f"[HitAura2] {msg}")


def tuple_of(v) -> tuple[float, float, float]:
    return (v.X, v.Y, v.Z)


# Enemies the aura must not hit. 2026-12-15: the game froze inside our TakeDamage right after
# hitting a CharClass_LoaderEXP (the Loader that explodes on death), gun without an element;
# skipping it stopped the freezes (confirmed in game). Shoot these yourself. To add one: after a
# freeze, the last "[HitAura2] hit ..." line in unrealsdk.log names its CharClass.
SKIP_CLASSES = ("CharClass_LoaderEXP",)


def world_pawns():
    # The level's own linked list of spawned pawns. NOT find_all: that also returns archetype
    # templates that live in no level, and calling native functions on those crashed the game.
    pawn = ENGINE.GetCurrentWorldInfo().PawnList
    while pawn is not None:
        yield pawn
        pawn = pawn.NextPawn


def enemies_in_range(me) -> list:
    friendly = ENGINE.GetCurrentWorldInfo().Game.IsFriendlyFire
    here = tuple_of(me.Location)
    reach = radius.value * 100  # ~1 unit = 1 cm, as in Treasure Radar
    return [
        pawn for pawn in world_pawns()
        # Only AI characters: it was also hitting vehicles and their turret seats
        # (WillowVehicle_WheeledVehicle, WillowWeaponPawn; 2026-12-15), which have no
        # StatusEffectComp and were near two crashes.
        if pawn.Class.Name == "WillowAIPawn"
        and pawn != me and not pawn.bDeleteMe and hasattr(pawn, "GetHealth") and pawn.GetHealth() > 0
        # Scripted actors (boss intros, cutscene puppets) froze/crashed the game when hit: only hit
        # pawns the game itself lets be damaged, that are visible and driven by an AI.
        and pawn.bCanBeDamaged and not pawn.bHidden and pawn.Controller is not None
        and not any(name in str(getattr(pawn, "AIClass", "")) for name in SKIP_CLASSES)
        and math.dist(here, tuple_of(pawn.Location)) < reach and not friendly(pawn, me)
    ]


STATE_FIELDS = ("Physics", "bCollideActors", "bBlockActors", "bHidden", "bCanBeDamaged", "bStasis",
                "DrawScale", "LastRenderTime", "bAmbientCreature", "bIsSpawning", "AIClass")


@keybind("Hit Aura 2: dump targets", "F5")
def dump_targets() -> None:
    """TEMPORARY: press while a not-yet-appeared mob is being hit, to find what marks it."""
    pc = ENGINE.GamePlayers[0].Actor
    world = ENGINE.GetCurrentWorldInfo()
    targets = enemies_in_range(pc.Pawn)
    unrealsdk.logging.info(f"[HitAura2] dump at t={world.TimeSeconds:.1f}: {len(targets)} targets")
    for pawn in targets:
        state = {f: getattr(pawn, f) for f in STATE_FIELDS if hasattr(pawn, f)}
        ctrl = pawn.Controller
        state["controller_state"] = str(ctrl.GetStateName()) if ctrl else None
        state["enemy"] = str(getattr(ctrl, "Enemy", None))
        state["dist_m"] = round(math.dist(tuple_of(pc.Pawn.Location), tuple_of(pawn.Location)) / 100, 1)
        unrealsdk.logging.info(f"[HitAura2] dump {pawn.Name} {state}")
    show_hud_message("Hit Aura 2", f"dumped {len(targets)} targets to the log")


def in_cutscene(pc) -> bool:
    return bool(getattr(pc, "bCinematicMode", False) or pc.Pawn.bHidden)


def shot_damage(gun) -> float:
    """One trigger pull: per-pellet InstantHitDamage x ProjectilesPerShot (confirmed in game:
    a 9-pellet shotgun had InstantHitDamage 19.6, ProjectilesPerShot 9)."""
    value = getattr(gun, "InstantHitDamage", 0)
    try:
        value = value[0]  # UE3 keeps one per fire mode
    except TypeError:
        pass
    return float(value or 0) * max(1, getattr(gun, "ProjectilesPerShot", 1) or 1)


effects_broken = False


def gun_effect(gun):
    """The gun's elemental status effect (e.g. Status_Incendiary), or None for a plain gun.
    Found in game: InstantHitDamageTypeDefinitions[0].StatusEffect."""
    for dt in getattr(gun, "InstantHitDamageTypeDefinitions", None) or ():
        if dt is not None and getattr(dt, "StatusEffect", None) is not None:
            return dt.StatusEffect
    return None


def apply_effect(pc, pawn, effect, gun) -> None:
    """ponytail: applies every pulse, skipping the gun's chance roll (RollChanceForStatusEffect
    takes 10 args); add a chance slider if guaranteed burns feel too strong."""
    global effects_broken
    if effects_broken or effect is None:
        return
    try:
        comp = pawn.StatusEffectComp
        if comp is not None:
            comp.ApplyStatusEffect(
                InstigatedBy=pc, DamageType=unrealsdk.find_class("WillowDmgSource_Bullet"),
                StatusEffectDefinition=effect, DamageCauser=gun, HitRegion=None, bIsFromSpreading=False,
            )
            log_once(f"applying {effect.Name}")
    except Exception as ex:  # keep the damage going even if effects can't be applied
        effects_broken = True
        unrealsdk.logging.warning(f"[HitAura2] status effect failed, damage only from now: {ex!r}")


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def tick(pc, _args, _ret, _func) -> None:
    global last_pulse, quiet_until
    me = pc.Pawn
    now = time.monotonic()
    if me is None or in_cutscene(pc):  # cutscene, or no body yet (loading): restart the wait
        quiet_until = now + resume_delay.value / 1000
        return
    if not active or me.Weapon is None or now < quiet_until or now - last_pulse < interval.value / 1000:
        return
    last_pulse = now
    try:
        gun = me.Weapon
        damage = max(1, round(shot_damage(gun) * power.value / 100))
        targets = enemies_in_range(me)  # collected first: kills unlink pawns from the list
        if not targets:
            return
        effect = gun_effect(gun)
        bal = getattr(gun.DefinitionData, "BalanceDefinition", None)
        log_once(f"pulse damage {damage}, gun {bal.Name if bal else gun.Name}, effect {effect.Name if effect else None}")
        source = unrealsdk.find_class("WillowDmgSource_Bullet")
        zero = unrealsdk.make_struct("Vector", X=0, Y=0, Z=0)
        with prevent_hooking_direct_calls():
            for pawn in targets:
                # An earlier hit this pulse may have killed/destroyed it (explosions, chain kills):
                # TakeDamage on a destroyed pawn is a native call on a dead actor. Suspected cause
                # of a no-dump crash while shooting with the aura on (2026-12-14), unconfirmed.
                if pawn.bDeleteMe or pawn.GetHealth() <= 0:
                    continue
                log_once(f"hitting a {pawn.Class.Name}")
                # File-only breadcrumb: if the game freezes in this TakeDamage, the last one names
                # the enemy to add to SKIP_CLASSES (how LoaderEXP was found, 2026-12-15).
                unrealsdk.logging.misc(f"[HitAura2] hit {pawn.Name} {getattr(pawn, 'AIClass', None)}")
                pawn.TakeDamage(damage, pc, pawn.Location, zero, source, unrealsdk.make_struct("TraceHitInfo"), gun)
                if not pawn.bDeleteMe and pawn.GetHealth() > 0:  # this hit may have killed it
                    apply_effect(pc, pawn, effect, gun)
    except Exception as ex:
        unrealsdk.logging.warning(f"[HitAura2] pulse failed, pausing: {ex!r}")
        set_active(False)


def set_active(on: bool) -> None:
    global active
    active = on


@keybind("Toggle Hit Aura 2", "F4")
def toggle() -> None:
    set_active(not active)
    show_hud_message("Hit Aura 2", f"{'ON' if active else 'OFF'} ({toggle.key})")  # key as bound now


build_mod(
    name="Hit Aura 2",
    description="Every enemy within the radius takes a hit from the gun you're holding, plus its element "
    "(burn, shock, ...), every pulse, without firing (through walls, no ammo). F4 pauses it.",
    auto_enable=True,
    options=[radius, interval, power, resume_delay],
    keybinds=[toggle, dump_targets],
)
