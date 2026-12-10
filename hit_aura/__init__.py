"""Hit Aura: enemies that come within the radius get shot with the gun in your hands, no button
needed. Numpad 3 toggles it.

Every few ticks we pick the nearest live enemy and hold the trigger; the AddSpread hook points each
shot at it while your camera stays put. Real shots, so element, crits, splash, fire rate, reloads
and ammo all still apply. Semi-auto guns are made to fire while held. Confirmed in game 2026-12-10
(moved out of the Trainer the same day).
"""

import math
import time

import unrealsdk
from mods_base import ENGINE, SliderOption, build_mod, get_pc, hook, keybind
from ui_utils import show_hud_message
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import WeakPointer

__version__ = "1.0"
__author__ = "Peter Nguyen"

radius = SliderOption("Radius (m)", 15, 5, 50, step=5, description="How close an enemy must be.")
active = False  # Numpad 3; starts off so loading the mod never starts shooting
target_ptr = WeakPointer()  # current target
firing = False  # we're the ones holding the trigger
ticks = 0


def log_once(msg: str, _seen: set[str] = set()) -> None:  # noqa: B006 - the shared set is the point
    if msg not in _seen:
        _seen.add(msg)
        unrealsdk.logging.info(f"[HitAura] {msg}")


def tuple_of(v) -> tuple[float, float, float]:
    return (v.X, v.Y, v.Z)


def aim_rotation(start, target) -> tuple[int, int]:
    """(pitch, yaw) in Unreal rotator units (65536 = full turn) to look from start at target."""
    dx, dy, dz = (t - s for t, s in zip(target, start))
    to_units = 32768 / math.pi
    return round(math.atan2(dz, math.hypot(dx, dy)) * to_units), round(math.atan2(dy, dx) * to_units)


def world_pawns():
    # The level's own linked list of spawned pawns. NOT find_all: that also returns archetype
    # templates that live in no level, and calling native functions on those crashed the game.
    pawn = ENGINE.GetCurrentWorldInfo().PawnList
    while pawn is not None:
        yield pawn
        pawn = pawn.NextPawn


# --- Aiming ------------------------------------------------------------------
# Done per shot in AddSpread, not in GetAdjustedAimFor: the game feeds that one into the camera
# too, which turned the view.
# ponytail: the Trainer's No Spread hooks AddSpread too; with both on, whichever hook's return
# wins decides the shot. If the aura stops steering with No Spread on, that's why.
@hook("WillowGame.WillowWeapon:AddSpread")
def steer_shot(obj, _args, _ret, _func):
    pc = get_pc(possibly_loading=True)
    pawn = pc.Pawn if pc is not None else None
    target = target_ptr() if active else None
    if target is None or pawn is None or obj.Owner != pawn:  # enemies use AddSpread too
        return None
    eye = tuple_of(pawn.Location)
    pitch, yaw = aim_rotation((eye[0], eye[1], eye[2] + pawn.BaseEyeHeight), tuple_of(target.Location))
    log_once("redirecting shots")
    return Block, unrealsdk.make_struct("Rotator", Pitch=pitch, Yaw=yaw, Roll=0)


# --- Semi-auto guns fire while held ------------------------------------------
# WillowWeapon.AutomaticBurstCount: 1 = semi-auto, 0 = full auto (confirmed 2026-12-09).
BURST_FIELD = "AutomaticBurstCount"
auto_guns: dict[str, tuple[WeakPointer, int]] = {}  # gun -> (gun, original value)


def make_automatic(gun) -> None:
    if gun is None or not hasattr(gun, BURST_FIELD):
        return
    key = str(gun)
    if key not in auto_guns:
        auto_guns[key] = (WeakPointer(gun), getattr(gun, BURST_FIELD))
    if getattr(gun, BURST_FIELD) != 0:
        setattr(gun, BURST_FIELD, 0)


def restore_guns() -> None:
    for gun_ptr, original in auto_guns.values():
        if (gun := gun_ptr()) is not None:
            setattr(gun, BURST_FIELD, original)
    auto_guns.clear()


# --- Walls -------------------------------------------------------------------
# The real bullets are the line-of-sight test. No engine visibility check works from the SDK here
# (2026-12-10, tested at a wall, the sky and an enemy in plain view): Trace (every flag, extent
# and caller) returns no actor and a (0,0,0) hit; FastTrace, LineOfSightTo (even on yourself) and
# CanSeeByPoints always return False. The game's auto-aim does see targets
# (AutoAimStrategy.InstantaneousTarget), but only the one under the crosshair.
# So if a target takes no damage from us for GIVE_UP seconds, something is in the way: skip it
# for BLOCK_FOR seconds and shoot the next one.
# ponytail: a reload longer than GIVE_UP also benches a visible target for a few seconds.
GIVE_UP = 1.5
BLOCK_FOR = 3.0
current_key = ""  # target we're shooting
since = 0.0  # when we started on it, or its last hit from us
blocked: dict[str, float] = {}  # target -> time it may be tried again


def find_target(pc):
    me = pc.Pawn
    friendly = ENGINE.GetCurrentWorldInfo().Game.IsFriendlyFire
    here = tuple_of(me.Location)
    now = time.monotonic()
    best, best_dist = None, radius.value * 100  # ~1 unit = 1 cm, as in Treasure Radar
    for pawn in world_pawns():
        if pawn == me or pawn.bDeleteMe or not hasattr(pawn, "GetHealth") or pawn.GetHealth() <= 0:
            continue
        dist = math.dist(here, tuple_of(pawn.Location))
        if dist < best_dist and blocked.get(str(pawn), 0) <= now and not friendly(pawn, me):
            best, best_dist = pawn, dist
    return best


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.POST_UNCONDITIONAL)
@hook("WillowGame.WillowVehicle:TakeDamage", Type.POST_UNCONDITIONAL)
def landed(obj, args, _ret, _func) -> None:
    global since
    if active and current_key and str(obj) == current_key and args.InstigatedBy == get_pc():
        since = time.monotonic()


# --- Loop --------------------------------------------------------------------
@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def tick(pc, _args, _ret, _func) -> None:
    global ticks, firing, current_key, since
    if not active or pc.Pawn is None:
        return
    ticks += 1
    if ticks % 6:  # ~10 scans a second
        return
    try:
        target = find_target(pc)
    except Exception as ex:
        unrealsdk.logging.warning(f"[HitAura] scan failed, turning off: {ex!r}")
        set_active(False)
        return
    now = time.monotonic()
    for key in [k for k, until in blocked.items() if until <= now]:
        del blocked[key]
    if target is not None:
        key = str(target)
        if key != current_key:
            current_key, since = key, now
        elif now - since > GIVE_UP:
            blocked[key] = now + BLOCK_FOR
            current_key = ""
            log_once(f"{target.Class.Name} took no damage, likely behind a wall: skipping it for a bit")
            target = None  # the next scan picks someone else
    target_ptr.replace(target)
    if target is not None:
        make_automatic(pc.Pawn.Weapon)
        # ponytail: re-pressed every scan so firing resumes after a reload; if that stutters
        # full-auto guns, press only on the first scan and after reloads.
        pc.StartFire(0)
        firing = True
    elif firing:
        pc.StopFire(0)
        firing = False


def set_active(on: bool) -> None:
    global active, firing, current_key
    active = on
    if on:
        return
    target_ptr.replace(None)
    current_key = ""
    blocked.clear()
    pc = get_pc(possibly_loading=True)
    if firing and pc is not None:
        pc.StopFire(0)
    firing = False
    restore_guns()


@keybind("Toggle Hit Aura", "NumPadThree")  # Unreal's name for numpad 3
def toggle() -> None:
    set_active(not active)
    show_hud_message("Hit Aura", "ON" if active else "OFF")


def on_disable() -> None:  # build_mod picks this up by name, as in the Trainer
    set_active(False)


build_mod(
    name="Hit Aura",
    description="Numpad 3: auto-shoots the nearest enemy within the radius with the gun you're holding. "
    "Your camera doesn't move; enemies behind walls are skipped after a moment.",
    auto_enable=True,  # safe: starts off until Numpad 3
    options=[radius],
    keybinds=[toggle],
)
