"""Loot Luck: makes rare-or-better gear the common case, and optionally rolls extra loot.

Rarity: BL2 loot pools pick a rarity by choosing between sub-pools named like
..._01_Common, _02_Uncommon, _04_Rare, _05_VeryRare, _06_Legendary, each with a weight. We
rewrite those weights (constants, so no game formula overrides them) and restore the
originals when the mod is disabled.

Extra rolls: hooks the same drop function as juso's DropChanceMultiplier
(github.com/juso40/bl2sdk_Mods); the implementation here is independent.
"""

import unrealsdk
from mods_base import SliderOption, build_mod, hook
from unrealsdk import logging
from unrealsdk.hooks import Type, prevent_hooking_direct_calls

__version__ = "2.0"
__author__ = "Peter Nguyen"


enabled = False  # sliders can change while the mod is off; only touch pools when on


def on_slider(_opt, _value) -> None:
    if enabled:
        apply_rarity()


rare_plus = SliderOption(
    "Rare or Better (%)", 85, 0, 100, step=5,
    description="Chance a drop is blue (rare) or better.",
).set_on_change(on_slider)
legendary = SliderOption(
    "Legendary (%)", 10, 0, 100, step=5,
    description="Chance a drop is orange (legendary). Part of the 'Rare or Better' share.",
).set_on_change(on_slider)
extra_rolls = SliderOption(
    "Extra Loot Rolls", 0, 0, 10,
    description="Extra times each enemy rolls its loot when it dies. 0 = normal amount of loot.",
)

# --- Rarity weights ----------------------------------------------------------
# Checked in this order: "veryrare" before "rare", "uncommon" before "common".
TIERS = ("legendary", "veryrare", "uncommon", "common", "rare")
# pool path -> {entry index: original (constant, attribute, init definition, scale)}
originals: dict[str, dict[int, tuple]] = {}


def tier_of(pool) -> str | None:
    name = str(pool.Name).lower() if pool is not None else ""
    return next((t for t in TIERS if t in name), None)


def tier_weights() -> dict[str, float]:
    plus = float(rare_plus.value)
    leg = min(float(legendary.value), plus)
    low, mid = 100 - plus, plus - leg
    # ponytail: fixed splits inside each band (60/40); add sliders if the mix needs tuning.
    return {"common": low * 0.6, "uncommon": low * 0.4, "rare": mid * 0.6, "veryrare": mid * 0.4, "legendary": leg}


def set_prob(prob, values) -> None:
    prob.BaseValueConstant, prob.BaseValueAttribute, prob.InitializationDefinition, prob.BaseValueScaleConstant = values


dumped = False  # full pool lists go to the log once per session


def log_long(title: str, items: list) -> None:
    """Long dumps go to unrealsdk.log only (misc level), 6 items per line.

    Info lines are also echoed to the in-game console, and a single multi-thousand-character
    line froze the console's input (seen twice, 2026-12-09).
    """
    log = getattr(logging, "misc", logging.info)  # lines stay short either way
    log(f"[LootLuck] {title} ({len(items)})")
    for start in range(0, len(items), 6):
        log(f"[LootLuck]   {items[start:start + 6]}")


def apply_rarity() -> None:
    global dumped
    weights = tier_weights()
    changed = []
    skipped = []  # pools with rarity-named children we did NOT treat as a rarity split
    for pool in unrealsdk.find_all("ItemPoolDefinition", exact=False):
        try:
            items = pool.BalancedItems
            tiers = [tier_of(e.ItmPoolDefinition) for e in items]
            if len({t for t in tiers if t}) < 2:  # not a rarity-split pool
                if any(tiers):
                    skipped.append(f"{pool.Name}{[str(e.ItmPoolDefinition.Name) for e in items if e.ItmPoolDefinition][:4]}")
                continue
            saved = originals.setdefault(pool._path_name(), {})
            # A tier can have several entries (e.g. VeryRare + VeryRare_Alien for E-tech);
            # split the tier's share between them so it isn't counted twice.
            per_tier = {t: tiers.count(t) for t in set(tiers) if t}
            for i, (entry, tier) in enumerate(zip(items, tiers)):
                if tier is None:
                    continue
                p = entry.Probability
                saved.setdefault(i, (p.BaseValueConstant, p.BaseValueAttribute, p.InitializationDefinition, p.BaseValueScaleConstant))
                set_prob(p, (weights[tier] / per_tier[tier], None, None, 1.0))
            changed.append(pool)
        except Exception as ex:
            logging.warning(f"[LootLuck] skipped pool {pool}: {ex!r}")
    logging.info(f"[LootLuck] rarity weights {weights} applied to {len(changed)} pools")
    if not dumped:
        dumped = True
        log_long("changed pools", sorted(str(p.Name) for p in changed))
        log_long("pools with one rarity tier (not changed)", sorted(skipped))
        # Read back a few so the log shows the write actually stuck.
        log_long("read-back", [
            f"{pool.Name}: {[(str(e.ItmPoolDefinition.Name), round(e.Probability.BaseValueConstant, 2)) for e in pool.BalancedItems if tier_of(e.ItmPoolDefinition)]}"
            for pool in changed[:3]
        ])
    apply_lists()


# --- Enemy drop lists ----------------------------------------------------------
# Enemies drop through ItemPoolListDefinitions: each entry (an ItemPoolInfo) is its own
# independent roll for one rarity pool (Pool_GunsAndGear_01_Common, ..._04_Rare, ...). So the
# sum of an entry set's chances is the expected gear per kill; we keep that sum and re-split it
# by the sliders, so loot amount stays the same and only rarity shifts.
list_originals: dict[str, dict[int, tuple]] = {}  # list path -> {entry index: original prob}
info_names: tuple[str, str] | None = None  # (pool field, probability field) of ItemPoolInfo


def info_fields(entry) -> tuple[str, str]:
    """ItemPoolInfo's field names, read from the struct itself (guessing them failed)."""
    global info_names
    if info_names is None:
        names = [str(p.Name) for p in entry._type._properties()]
        pool = next(n for n in names if "pool" in n.lower() and "prob" not in n.lower())
        prob = next(n for n in names if "prob" in n.lower())
        info_names = (pool, prob)
        getattr(logging, "misc", logging.info)(f"[LootLuck] ItemPoolInfo fields {names} -> pool={pool}, chance={prob}")
    return info_names


def eval_prob(prob) -> float | None:
    """Value of an AttributeInitializationData when it is a plain number; None if it can't be read."""
    if prob.InitializationDefinition is not None:
        return None
    attr = prob.BaseValueAttribute
    if attr is None:
        return prob.BaseValueConstant * prob.BaseValueScaleConstant
    for resolver in getattr(attr, "ValueResolverChain", ()):  # drop-odds attributes are usually one constant
        if resolver is not None and hasattr(resolver, "ConstantValue"):
            return resolver.ConstantValue * prob.BaseValueScaleConstant
    return None


RANK = {"common": 0, "uncommon": 1, "rare": 2, "veryrare": 3, "legendary": 4}


# --- Level gates ---------------------------------------------------------------
# Each gear balance lists grades with a minimum game stage. Early in the game the rare+
# balances aren't allowed yet, so a rare roll yields nothing and only white/green drop (seen
# 2026-12-09: 24 drops, all common/uncommon, at 75% rare+ weights). mopioid's Loot Randomizer
# lowers the same gate (Grades[...].GameStageRequirement.MinGameStage = 1). The item's own
# level still comes from the area, so it isn't over-levelled.
gate_originals: dict[str, dict[tuple[int, int], int]] = {}  # balance path -> {(m, g): MinGameStage}


def lower_gates() -> None:
    lowered, examples, failed = 0, [], 0
    try:
        balances = list(unrealsdk.find_all("InventoryBalanceDefinition", exact=False))
    except Exception as ex:
        logging.warning(f"[LootLuck] could not list balances: {ex!r}")
        return
    for bal in balances:
        try:
            saved = gate_originals.setdefault(bal._path_name(), {})
            for m, manu in enumerate(bal.Manufacturers):
                for g, grade in enumerate(manu.Grades):
                    req = grade.GameStageRequirement
                    if (m, g) not in saved and req.MinGameStage > 1:
                        saved[(m, g)] = req.MinGameStage
                        if tier_of(bal) in ("rare", "veryrare", "legendary") and len(examples) < 8:
                            examples.append(f"{bal.Name}: {req.MinGameStage}")
                        req.MinGameStage = 1
                        lowered += 1
        except Exception as ex:
            failed += 1
            if failed == 1:
                logging.warning(f"[LootLuck] could not read grades of {bal.Name}: {ex!r}")
    logging.info(f"[LootLuck] level gates lowered to 1 on {lowered} grades ({failed} balances unreadable)")
    log_long("rare+ balances' original min level", examples)


def restore_gates() -> None:
    for path, saved in gate_originals.items():
        try:
            bal = unrealsdk.find_object("InventoryBalanceDefinition", path)
            for (m, g), original in saved.items():
                bal.Manufacturers[m].Grades[g].GameStageRequirement.MinGameStage = original
        except Exception as ex:
            logging.warning(f"[LootLuck] could not restore gates of {path}: {ex!r}")
    gate_originals.clear()


def apply_lists() -> None:
    weights = tier_weights()
    total_w = sum(weights.values()) or 1.0
    exact, swapped, failed = [], [], []
    for pool_list in unrealsdk.find_all("ItemPoolListDefinition", exact=False):
        try:
            entries = list(pool_list.ItemPools)
            if not entries:
                continue
            pool_f, prob_f = info_fields(entries[0])
            tiers = [tier_of(getattr(e, pool_f)) for e in entries]
            if len({t for t in tiers if t}) < 2:
                continue
            idx = [i for i, t in enumerate(tiers) if t]
            # Originals are captured once, before our first write: (4 prob fields, value or None).
            saved = list_originals.setdefault(pool_list._path_name(), {})
            for i in idx:
                p = getattr(entries[i], prob_f)
                saved.setdefault(i, (p.BaseValueConstant, p.BaseValueAttribute, p.InitializationDefinition,
                                     p.BaseValueScaleConstant, eval_prob(p)))
            if all(saved[i][4] is not None for i in idx):
                # Plain numbers: keep the total (expected gear per kill), re-split it by the sliders.
                budget = sum(saved[i][4] for i in idx)
                per_tier = {t: tiers.count(t) for t in set(tiers) if t}
                for i in idx:
                    set_prob(getattr(entries[i], prob_f), (budget * weights[tiers[i]] / total_w / per_tier[tiers[i]], None, None, 1.0))
                exact.append(f"{pool_list.Name} total={budget:.3g}")
            else:
                # The game computes these chances (level/playthrough formulas) so we can't read
                # them. Reverse them across rarities instead: the chance the game gives the lowest
                # rarity goes to the highest, and so on. Same set of chances, so the same amount
                # of loot; the sliders don't apply here.
                # ponytail: a swap, not the slider's exact split; exact would mean evaluating
                # the game's formulas, which the SDK doesn't expose to us here.
                order = sorted(idx, key=lambda i: RANK[tiers[i]])
                for k, i in enumerate(order):
                    set_prob(getattr(entries[i], prob_f), saved[order[-1 - k]][:4])
                swapped.append(f"{pool_list.Name} {[tiers[i] for i in order]}")
        except Exception as ex:
            failed.append(f"{pool_list.Name}: {ex!r}")
    logging.info(f"[LootLuck] enemy drop lists: {len(exact)} rebalanced, {len(swapped)} swapped, {len(failed)} failed")
    log_long("lists rebalanced (exact)", exact)
    log_long("lists swapped (game-computed chances)", swapped)
    if failed:
        log_long("lists failed", failed)
    lower_gates()


def restore_lists() -> None:
    for path, saved in list_originals.items():
        try:
            pool_list = unrealsdk.find_object("ItemPoolListDefinition", path)
            entries = pool_list.ItemPools
            prob_f = info_names[1] if info_names else "PoolProbability"
            for i, values in saved.items():
                set_prob(getattr(entries[i], prob_f), values[:4])
        except Exception as ex:
            logging.warning(f"[LootLuck] could not restore list {path}: {ex!r}")
    list_originals.clear()


def restore_rarity() -> None:
    for path, saved in originals.items():
        try:
            pool = unrealsdk.find_object("ItemPoolDefinition", path)
            items = pool.BalancedItems
            for i, values in saved.items():
                set_prob(items[i].Probability, values)
        except Exception as ex:
            logging.warning(f"[LootLuck] could not restore {path}: {ex!r}")
    originals.clear()


# A new map can load pools we haven't seen; re-apply when the player's pawn changes.
last_pawn = ""


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def map_watch(pc, _args, _ret, _func) -> None:
    global last_pawn
    pawn = str(pc.Pawn) if pc.Pawn is not None else ""
    if pawn and pawn != last_pawn:
        last_pawn = pawn
        apply_rarity()


# --- Extra rolls -------------------------------------------------------------
@hook("WillowGame.WillowPawn:DropLootOnDeath")
def drop_loot(obj, args, _ret, func) -> None:
    if extra_rolls.value <= 0:
        return
    try:
        with prevent_hooking_direct_calls():  # our own extra calls must not re-enter this hook
            for _ in range(extra_rolls.value):
                func(args.Killer, args.DamageType, args.DamageTypeDefinition)
        logging.info(f"[LootLuck] +{extra_rolls.value} rolls for {obj.Class.Name}")
    except Exception as ex:
        logging.warning(f"[LootLuck] extra roll failed: {ex!r}")


def on_enable() -> None:
    global enabled
    enabled = True
    apply_rarity()


def on_disable() -> None:
    global enabled, last_pawn
    enabled = False
    restore_rarity()
    restore_lists()
    restore_gates()
    last_pawn = ""


build_mod(
    name="Loot Luck",
    description="Most drops are rare or better (adjustable), plus optional extra loot rolls.",
    auto_enable=True,
    options=[rare_plus, legendary, extra_rolls],
)
