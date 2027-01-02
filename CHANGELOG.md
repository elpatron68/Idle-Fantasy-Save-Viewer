# Changelog

All notable changes to the Idle Fantasy Save Viewer are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [2027-01-02]

Idle Fantasy v2.5.x save fields.

### Added

- **Hats (`feature_state.hats`):** worn hat, boss and Awakened crowns found (x/21, EN/DE names), Tower Crown status; worn-hat rule matches the app (before the first choice the old "show crown" switch decides). Overview.
- **Cancelled repeat runs (`feature_state.repeat_stopped`):** dungeon runs and boss fights a death or loss stopped, until the next collect summary. Combat tab.
- Sync: hat list (crown bosses from `Hats.kt`, Tower summit floor) in `endgame.json`; `hats` and `repeat_stopped` feature classes in `save_schema.json`.

## [2026-12-27]

Idle Fantasy v2.4.3 blueprint fields.

### Added

- **Blueprints:** catalyst per step (ash for Runecrafting/Herblore), current step progress, and byproduct targets per run (`extra_plan` / `extra_produced`, e.g. gems from Mining).
- Save-format guard now also covers the classes nested inside a feature (`Blueprint`, `BlueprintRun`, `BlueprintStep`) via `feature_classes` in `save_schema.json`; previously only a feature's top-level fields were checked, so these v2.4.3 fields slipped through.

## [2026-12-26]

Save Viewer update for Idle Fantasy v2.4.x exports.

### Added

- **`feature_state` support:** v2.4 stores new player state in a top-level `feature_state` object instead of `flags`; the viewer now reads it.
- **Trials (Hard Mode):** 12-rung ladder with clears toward the Conqueror's Mark, runs, best kills, locked rungs; Awakened boss kills and crafted Awakened items (Combat tab).
- **Tempering:** Tempered tier (+% bonus) and socketed boss gem per item (Equipment tab).
- **Blueprints (v2.4.2):** Saved production chains and running/paused runs with progress (Overview).
- Save-format guard now also covers `feature_state` (feature keys and their fields from upstream `FeatureState.kt`); unknown feature data is listed as an import note.

### Fixed

- Achievement sync missed achievements whose group is a Kotlin constant (the 8 new Trials achievements).

## [2026-12-18]

Save Viewer update for Idle Fantasy v2.3.x exports.

### Added

- **Achievements tab:** All regular and hidden achievements (names/descriptions in English and German, synced from the game), earned date, filter all/earned/open, lifetime stats.
- **Enchanting:** Enchantments per item with effect, tier and roll quality, pending roll, gear presets on the Equipment tab; Enchanting recipes for the training advisor.
- **Raids:** Raid boss kills and hired raid mercenaries (with names) on the Combat tab.
- **Town sieges:** Threat, record, warlords, incoming warband, supplies loadout, guard pet and recent siege history on the Combat tab.
- **Pets & story:** Pet names and levels, Pet Arena summary; story chapter, island name and letters on the Quests → Story tab.
- **Smaller fields:** Tower attack/defense bonus, hoed plots, quest generation times, seasonal bounty reset, race change, pending slayer dungeon.
- **Save format guard:** `game_data/save_schema.json` (PlayerExport/PlayerFlags fields from upstream `PlayerModels.kt`) plus `test_save_schema.py`; unknown flags in an imported save are listed as import notes. `IF_SAVE_PATH=… python3 test_save_schema.py` checks a real export.

### Changed

- `scripts/sync_game_data.py` also writes `game_data/endgame.json` (achievements, enchant labels, mercenaries, raid bosses, siege factions, pets) and `game_data/save_schema.json`.
- Sync workflow runs the schema check as its last step, so a new game field turns the job red without blocking the data sync.

## [2026-09-26]

Save Viewer update for newer Idle Fantasy exports (v1.14.8+ flags), plus CI/deploy fixes and documentation.

### Added

- **Combat loadout (Paket 1):** Boss/dungeon repeat snapshots, food eat order, shop XP boost expiry in parser and UI.
- **Farming & guild (Paket 2):** Farming meta (magic bean, fertilizer, last crops), monument touch day, prayer pity, guild daily tier counts and quest reset levels.
- **Elder Isle & heirlooms (Paket 3):** Elder Isle progress (skills, craft queue, sigils, quests), heirloom mirror sessions in overview.
- **Quests & skills (Paket 4):** Quest reset hour and next reset times on daily/weekly/guild tabs; Elder Isle skills table on Skills tab; blessing expiry and last XP boost purchase on overview.
- **Character & events (Paket 5):** Character creation time, shop “keep one of each”, in-game auto-backup summary (no folder URI), structured carnival difficulties and last tab.
- **Feintuning:** In-game UI preferences (theme, compact numbers, font scale); compact number formatting in the viewer when enabled in the save; Elder main quests listed by name; `heirlooms.json` rebuilt from upstream `equipment.json` via `scripts/sync_game_data.py`.
- **CHANGELOG.md** (this file).

### Changed

- **README:** Extended feature list and “Overview (extended save fields)” section; sync docs include heirlooms.
- **Upstream sync workflow:** Resolve `main` via `git ls-remote` instead of GitHub REST API to avoid rate limits (403).

### Fixed

- **Deploy CI:** Install dependencies before `import app` smoke test (continues to run parser/advisor tests on deploy).

## [2026-09-02]

### Added

- v1.14.8 overview features: heirlooms, hired mercenaries, seasonal extras, queue duration, locked items, bulk-sell receipts.

### Fixed

- **Docker:** Include `heirloom_data.py` in image (502 on production).
- **Deploy CI:** `pip install` before application smoke test.

## [2026-08-24]

Earlier releases: house tab, prestige, combat loadout foundations, inventory categories, README/screenshots, Plausible URL redaction. See git history and merged PRs #3–#7.

[2026-09-26]: https://github.com/elpatron68/Idle-Fantasy-Save-Viewer/compare/0e7309b...720f057
