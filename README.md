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
> level-gate lowering, Trainer's Backpack Slots, and Auto Pickup's Minimum Rarity.
>
> Debug output from every mod goes to `<game>\Binaries\Win32\Plugins\unrealsdk.log`.

### Auto Pickup (`auto_pickup/`)

Picks up loot near the player automatically. Items you drop yourself stay on the ground.
Settings in **Mods > Auto Pickup**:

| Option | What it does |
|---|---|
| Range (%) | Pickup and container range, as a percent of the normal "press E" distance |
| Auto-open Containers | Opens chests, ammo boxes, lockers, etc. in range, like pressing E |
| Pick Up | Toggles for money & eridium, ammo & health, weapons, shields, grenade mods, relics, class mods, skins & other |
| Minimum Gear Level | Skips gear below this level (0 = any) |
| Minimum Rarity | Any / Green+ / Blue+ / Purple+ / Orange only. Read from the item's balance name; named uniques are always picked up |
| Weapon Elements | Which weapon elements to pick up (non-elemental, fire, shock, corrosive, slag, explosive) |

Successful pickups are logged as `[AutoPickup] picked ...` (with the balance name, which shows
rarity), and gear left for its rarity as `[AutoPickup] left (rarity) ...`.
The rarity rule has a quick check outside the game: `python tests/test_rarity.py`.

### Trainer (`trainer/`)

Offline cheats, all set from **Mods > Trainer** (no hotkeys). Everything starts Off.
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
| Run Speed / Jump Height | Movement and jump multipliers: 100% = normal, up to 300% = x3 |
| Ghost | Toggle fly/noclip mode, plus flying speed |
| Actions | Kill all enemies, level up, unlock next OP level, revive self, restock shops, suicide, teleport to next fast travel station / map exit |

Rewritten from [Apple's Borderlands Cheats](https://github.com/apple1417/willow2-sdk-mods) by apple1417.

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
   ```
3. Start the game. **Mods** appears on the main menu.

While the game is running, reload a mod after editing with the console command `rlm auto_pickup`.

To remove all mods, delete `Binaries\Win32\ddraw.dll` from the game folder.

## License

Apache License 2.0, see [LICENSE](LICENSE), except `trainer/`, which is derived from GPL-3.0 code
and is licensed GPL-3.0 (see [trainer/LICENSE](trainer/LICENSE)).
