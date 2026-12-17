# Borderlands 2 Mods

Personal quality-of-life mods for Borderlands 2, written in Python for the community
[willow2 Python SDK](https://github.com/bl-sdk/willow2-mod-manager).

## Disclaimer

- This project is for **educational and personal use only**. It is a learning exercise in how
  Unreal Engine 3 games can be extended with Python.
- It is intended for **offline / single-player** play. It is not meant to cheat in online play,
  gain an advantage over other players, or harm anyone's experience.
- It does **not** include, modify or redistribute any game files or assets. The mods only run
  alongside a legitimately owned copy of the game, through the community SDK.
- It does not bypass DRM, copy protection or anti-cheat.
- This project is **not affiliated with or endorsed by** Gearbox Software, 2K Games or Take-Two
  Interactive. Borderlands is a trademark of its respective owners.
- Provided **as is, without warranty**. Back up your saves (`Documents\My Games\Borderlands 2\WillowGame\SaveData`)
  before using any mod. Use at your own risk.

## Mods

> **Status (2026-12-08):** Auto Pickup has been played with (weapon pickup and container opening
> fixed after testing). Tested 2026-12-09: Always Crit (152/152 hits flagged critical by the
> game), Hold to Fire (pistols switch from `AutomaticBurstCount` 1 to 0 and fire while held),
> Loot Luck extra rolls, Loot Luck rarity weights applying (97 pools, 28 enemy drop lists),
> Damage Multiplier, Run Speed and Jump Height. Not yet confirmed in game: the actual rarity mix
> of drops (24 early-game drops were all white/green before the level-gate change), Loot Luck's
> level-gate lowering, Trainer's Backpack Slots, Auto Pickup's Minimum Rarity, level-relative
> filter and junk/treasure container split. Treasure Radar's chest markers, labels and toggle
> key work in game (2026-12-09); its height hint, weapon-chest option and drop/vault markers are
> not confirmed yet.
>
> Debug output from every mod goes to `<game>\Binaries\Win32\Plugins\unrealsdk.log`. If the game
> crashes with no Python error (and no `.dmp`), the Trainer's crash handler has written every mod's
> Python stack at that moment to `<game>\sdk_mods\crash_trace.log` (needs a game restart to start).
> A **freeze** (Windows says "stopped interacting") does not write there: the old 8 s freeze
> watchdog was removed (2026-12-16) because its own stack dump crashed the game when you tabbed
> back in. Find freezes through the Windows Application log and each mod's breadcrumb lines.

### Auto Pickup (`auto_pickup/`)

Picks up loot near the player automatically. Items you drop yourself stay on the ground.
Settings in **Mods > Auto Pickup**:

| Option | What it does |
|---|---|
| Range (%) | Pickup and container range, as a percent of the normal "press E" distance |
| Auto-open Junk Containers | Opens ammo boxes, coolers, safes, lockers, dumpsters, piles… in range, like pressing E (on) |
| Auto-open Weapon Chests | The plain long weapon chests (Bandit, Dahl, Hyperion) (on) |
| Auto-open Treasure Chests | Also opens the other chests: red, pirate, Hyperion… (off, so you can find them; see Treasure Radar). The Golden Chest is never opened, since it spends Golden Keys |
| Pick Up | Toggles for money & eridium, ammo & health, weapons, shields, grenade mods, relics, class mods, skins & other |
| Max Levels Below Me | Leaves gear more than this many levels below your character; follows your level (80 = any level) |
| Minimum Rarity | Any / Green+ / Blue+ / Purple+ / Orange only. Read from the item's balance name; named uniques are always picked up. A numbered name with no rarity word is a named unique only from grade 3 up (`GM_AreaEffect_1_NoInterp` is a common grenade) |
| Weapon Elements | Which weapon elements to pick up (non-elemental, fire, shock, corrosive, slag, explosive) |

Successful pickups are logged as `[AutoPickup] picked ...` (with the balance name, which shows
rarity), and gear left for its rarity as `[AutoPickup] left (rarity) ...`.
The rarity rule has a quick check outside the game: `python tests/test_rarity.py`.

**Treasure chest or junk?** A loot container is any interactive object with a loot balance. It
counts as a treasure chest when its definition name has "Chest" or "Epic" in it, unless it also
has "Ammo" or "Cash" (the DLCs' ammo/cash chests are junk boxes). This matches how the game files
them (`ChestGrades` vs `LootableGrades` in `GD_Balance_Treasure`), DLCs included.
`python tests/test_containers.py` checks the rule against real names and that Auto Pickup and
Treasure Radar agree.

### Treasure Radar (`treasure_radar/`)

Markers through walls, with name and distance. It only reads and draws, never opens or picks up
anything. **Numpad 1** (rebindable) shows/hides it. Settings in **Mods > Treasure Radar**:

| Option | What it does |
|---|---|
| Mark Treasure Chests | Unopened chests: red chest in red, Golden Chest gold, others blue. The marker goes once it's opened |
| Mark Weapon Chests | The plain weapon chests, in white (off) |
| Mark Drops | Off / Purple+ / Legendary: gear on the ground, until picked up. A legendary also shows a message once, in case your backpack is full |
| Mark Vault Symbols | The hidden Cult of the Vault symbols. The game keeps no readable "found" flag, so one you've pressed E on counts as found and stays hidden; walking past doesn't count (saved in `treasure_radar/found_vaults.json`) |
| Max Distance (m) | 0 = whole map; ~50 = only hints when you're close |
| Show Height | Adds "up 12m" / "down 8m" when the target is a storey or more above or below you |

Markers are placed with the radar's own world-to-screen math (`Canvas.Project` doesn't work at
this point of the frame), checked by `python tests/test_radar_projection.py`.

### Trainer (`trainer/`)

Offline cheats, all set from **Mods > Trainer**; **Numpad 2** (rebindable) toggles ghost mode.
Everything starts Off.
Money, XP, levels and items gained while cheating are saved permanently, so back up your saves first.

| Option | What it does |
|---|---|
| God Mode | Off / 1 HP (take damage, never die) / Full (no damage, no knockback) |
| Infinite Ammo | Off / Infinite reserve (still reload) / No reload. Both give infinite grenades |
| No Recoil | View doesn't kick up or sideways when firing |
| No Spread / Sway | Shots land dead centre, crosshair stays closed, scopes don't drift (shotgun pellets all hit one spot) |
| Instant Cooldown | Action skill is ready again right away |
| Damage Multiplier | Scales damage you deal to enemies: 100% = normal, 200% = x2, 300% = x3 |
| Always Crit | Makes every hit region a crit spot, so every hit is a real critical (yellow numbers, on-crit skill procs) |
| Hold to Fire | Semi-auto guns (most pistols) keep firing while you hold the trigger |
| Backpack Slots | Backpack size, up to 200 (0 = the game's normal size) |
| One Shot Kills | Any hit you land kills (XP still counts) |
| Free Shops | Vendors, buyback, shop reset and Black Market cost nothing |
| Passive Enemies | Off / Neutral (ignore you until attacked) / Friendly |
| Run Speed / Jump Height | Movement and jump multipliers: 100% = normal. Run Speed goes up to 500% (x5) and **Numpad +/-** change it by 100; Jump Height goes up to 300% (x3) |
| Ghost | Toggle fly/noclip mode (button or Numpad 2), plus flying speed |
| Actions | Kill all enemies, level up, unlock next OP level, revive self, restock shops, suicide, teleport to next fast travel station / map exit, go to the selected quest (Numpad 5): the marker the HUD shows, travelling first (even to an undiscovered map) when the current step or turn-in is in another map |

Rewritten from [Apple's Borderlands Cheats](https://github.com/apple1417/willow2-sdk-mods) by apple1417.

### Hit Aura (`hit_aura/`)

**Numpad 3** (rebindable) turns it on and off; it starts off. While on, it shoots the nearest
enemy within the radius (5–50 m, in **Mods > Hit Aura**) with the gun you hold, no button needed.
Only the bullets are aimed (hooked in `WillowWeapon:AddSpread`); your camera doesn't move. Real
shots, so ammo, element, crits and fire rate apply, and semi-auto guns fire while held.
Confirmed in game.

Walls: no engine visibility check (Trace, FastTrace, LineOfSightTo, CanSeeByPoints) works from the
SDK here; they all return blank. So the bullets are the check: an enemy that takes no damage for
1.5 s is skipped for 3 s. With the Trainer's No Spread on too, both hook `AddSpread`, so the aim
may fight; turn No Spread off if shots stop following enemies.
`python tests/test_aura_aim.py` checks the aim math.

### Hit Aura 2 (`hit_aura_2/`)

Every enemy within the radius takes a hit from the gun you hold, plus its element (burn, shock,
corrode, slag), every pulse, without firing: through walls and with no ammo. On while the mod is
enabled; **F4** (rebindable) pauses it, and the on/off message shows the key currently bound.
Settings in **Mods > Hit Aura 2**: Radius (5–50 m), Pulse Every (100–2000 ms), Damage (% of one
shot). Confirmed in game:

- Damage: the enemy's `TakeDamage` with your gun as the cause and you as the attacker, so kills
  give XP. One shot = `InstantHitDamage` × `ProjectilesPerShot` (pellets).
- Element: `TakeDamage` carries none, so each surviving enemy also gets the gun's status effect via
  `StatusEffectComp.ApplyStatusEffect`, on every pulse (no chance roll).
  `CheatApplyStatusEffect` runs but does nothing in the released game.
- No crits: the hits name no body part.

Safety (untested): hitting scripted actors during boss intros and cutscenes froze or crashed the
game. Now the aura pauses during cutscenes and while you have no body (loading), then waits
**Resume Delay** (0–5000 ms, default 1500) before hitting again. It skips pawns that can't be
damaged, are hidden, or have no AI controller, and hits only plain AI characters (`WillowAIPawn`:
no vehicles or turret seats), skipping any already killed earlier in the same pulse.

The "crashes" during kill bursts (2026-12-14/15) were freezes inside the aura's `TakeDamage` on
the exploding Loader (`CharClass_LoaderEXP`). The aura now skips every class in `SKIP_CLASSES`
(only that one so far), and the freezes stopped (confirmed in game). Each hit writes a file-only
`[HitAura2] hit <pawn> <CharClass>` line to `unrealsdk.log`: after a new freeze, the last one
names the enemy to add. **F5** dumps every in-range target's state to the
log, a temporary aid for finding how the game marks mobs that haven't appeared yet.

### Auto Sell (`auto_sell/`)

Opening any vendor sells backpack gear automatically. Favorites are never sold; items you marked
as trash always are; equipped gear is untouched. Settings in **Mods > Auto Sell**: Sell Rarity At
or Below (Off … Very Rare, default Uncommon; legendaries and named uniques never sell by rarity)
and Sell Levels Below Mine (0 = off). An item sells if either matches. It marks each match as
trash and calls the game's own `SellAllTrash()`, which pays you. Rarity uses Auto Pickup's
`rank_from_name`, so Auto Pickup must be installed. **Unconfirmed in game.**
`python tests/test_auto_sell.py` checks the rules.

### Loot Luck (`loot_luck/`)

Makes rare-or-better gear the norm. BL2's loot pools choose a rarity by weighting sub-pools
(`_01_Common` … `_06_Legendary`); this rewrites those weights while the mod is on and restores
the originals when it is turned off. Applies to every pool that picks a rarity, so enemies,
chests and vendors alike. Settings in **Mods > Loot Luck**:

| Option | What it does |
|---|---|
| Rare or Better (%) | Chance a drop is blue or better (default 85) |
| Legendary (%) | Chance a drop is orange, taken out of the Rare or Better share (default 10) |
| Extra Loot Rolls | Extra drops from each enemy on death, 0–10 (default 0) |

Enemy drop lists (`ItemPoolListDefinition`) roll each rarity separately. Where their chances are
plain numbers, the total is kept and re-split by the sliders. Badass, chubby and raid boss lists
use chances the game computes, so those are reversed across rarities instead (what common had,
legendary gets): same amount of loot, much rarer, but not the exact slider split.

The extra-roll hook is the one used by [DropChanceMultiplier](https://github.com/juso40/bl2sdk_Mods) by juso.

## Setup

1. Install the SDK: unzip `willow2-sdk.zip` from the
   [SDK releases](https://github.com/bl-sdk/willow2-mod-manager/releases) into the game folder
   (the one with `Binaries` and `WillowGame`).
2. Link each mod folder into the game's `sdk_mods` (PowerShell):
   ```powershell
   New-Item -ItemType Junction -Path "<game>\sdk_mods\auto_pickup" -Target "<this repo>\auto_pickup"
   New-Item -ItemType Junction -Path "<game>\sdk_mods\trainer" -Target "<this repo>\trainer"
   New-Item -ItemType Junction -Path "<game>\sdk_mods\loot_luck" -Target "<this repo>\loot_luck"
   New-Item -ItemType Junction -Path "<game>\sdk_mods\treasure_radar" -Target "<this repo>\treasure_radar"
   New-Item -ItemType Junction -Path "<game>\sdk_mods\hit_aura" -Target "<this repo>\hit_aura"
   New-Item -ItemType Junction -Path "<game>\sdk_mods\hit_aura_2" -Target "<this repo>\hit_aura_2"
   New-Item -ItemType Junction -Path "<game>\sdk_mods\auto_sell" -Target "<this repo>\auto_sell"
   ```
3. Start the game. **Mods** appears on the main menu.

While the game is running, reload a mod after editing with the console command `rlm auto_pickup`.

To remove all mods, delete `Binaries\Win32\ddraw.dll` from the game folder.

## License

Apache License 2.0, see [LICENSE](LICENSE), except `trainer/`, which is derived from GPL-3.0 code
and is licensed GPL-3.0 (see [trainer/LICENSE](trainer/LICENSE)).
