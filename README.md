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
> fixed after testing); the container-opening crash fix and the whole Trainer are not yet tested in game.

### Auto Pickup (`auto_pickup/`)

Picks up loot near the player automatically. Items you drop yourself stay on the ground.
Settings in **Mods > Auto Pickup**:

| Option | What it does |
|---|---|
| Range (%) | Pickup and container range, as a percent of the normal "press E" distance |
| Auto-open Containers | Opens chests, ammo boxes, lockers, etc. in range, like pressing E |
| Pick Up | Toggles for money & eridium, ammo & health, weapons, shields, grenade mods, relics, class mods, skins & other |
| Minimum Gear Level | Skips gear below this level (0 = any) |
| Weapon Elements | Which weapon elements to pick up (non-elemental, fire, shock, corrosive, slag, explosive) |

Successful pickups are logged in the console (`~`) as `[AutoPickup] picked ...`.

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
| One Shot Kills | Any hit you land kills (XP still counts) |
| Free Shops | Vendors, buyback, shop reset and Black Market cost nothing |
| Passive Enemies | Off / Neutral (ignore you until attacked) / Friendly |
| Ghost | Toggle fly/noclip mode, plus flying speed |
| Actions | Kill all enemies, level up, unlock next OP level, revive self, restock shops, suicide, teleport to next fast travel station / map exit |

Rewritten from [Apple's Borderlands Cheats](https://github.com/apple1417/willow2-sdk-mods) by apple1417.

## Setup

1. Install the SDK: unzip `willow2-sdk.zip` from the
   [SDK releases](https://github.com/bl-sdk/willow2-mod-manager/releases) into the game folder
   (the one with `Binaries` and `WillowGame`).
2. Link each mod folder into the game's `sdk_mods` (PowerShell):
   ```powershell
   New-Item -ItemType Junction -Path "<game>\sdk_mods\auto_pickup" -Target "<this repo>\auto_pickup"
   New-Item -ItemType Junction -Path "<game>\sdk_mods\trainer" -Target "<this repo>\trainer"
   ```
3. Start the game. **Mods** appears on the main menu.

While the game is running, reload a mod after editing with the console command `rlm auto_pickup`.

To remove all mods, delete `Binaries\Win32\ddraw.dll` from the game folder.

## License

Apache License 2.0, see [LICENSE](LICENSE), except `trainer/`, which is derived from GPL-3.0 code
and is licensed GPL-3.0 (see [trainer/LICENSE](trainer/LICENSE)).
