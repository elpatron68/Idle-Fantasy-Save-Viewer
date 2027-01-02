"""Smoke tests for save parsing against current Idle Fantasy exports."""

from __future__ import annotations

import unittest
from pathlib import Path

from categories import categorize_item
from parser import normalize_save, parse_save_file
from validation import analyze_save


def _save(**overrides) -> dict:
    base = {
        "exported_at": 1_700_000_000_000,
        "coins": 100,
        "sig": "abc123",
        "skillLevels": {"mining": 10, "agility": 99},
        "skillXp": {"mining": 1000, "agility": 14_000_000},
        "inventory": {
            "iron_ore": 50,
            "slayer_helm": 1,
            "mithril_pickaxe": 1,
            "staff_of_fire": 1,
            "archers_ring": 2,
            "magic_herb": 4,
            "oak_bookshelf": 1,
        },
        "equipped": {"head": "slayer_helm"},
        "flags": {
            "character_name": "Tester",
            "ironman": False,
            "equipped_title": "godslayer",
            "unlocked_titles": ["godslayer", "devout"],
            "skill_prestige": {"agility": 3},
            "prestige_points_earned": {"agility": 9, "attack": 3},
            "prestige_nodes": {"agility": ["agility_endurance_1"]},
            "tower_current_floor": 80,
            "tower_best_floor": 86,
            "tower_milestones": [10, 20],
            "tower_xp_bonus_pct": 3,
            "tower_hp_bonus": 5,
            "tower_coin_bonus_pct": 0,
            "hired_worker": {"tier": "MASTER", "daily_name": "Ymir", "session_queue": []},
            "armor_loadouts": {"magic": {"head": "slayer_helm", "cape": "magic_cape"}},
            "active_slayer_task": {
                "enemy_key": "hellhound",
                "target_kills": 13,
                "kills_completed": 4,
                "xp_per_kill": 78,
                "task_points": 9,
            },
            "foretelled_tasks": [
                {"enemy_key": "goblin", "target_kills": 32, "kills_completed": 0, "xp_per_kill": 15, "task_points": 3},
            ],
            "town_building_tiers": {"inn": 2, "garden": 1},
            "monument_tier": 2,
            "monument_fund": 0,
            "seasonal_tokens_by_event": {"sunspire_solstice_2026": 125},
            "seasonal_bounty_slots": ["sunspire_firewood"],
            "seasonal_bounty_progress": {"sunspire_firewood": 20},
            "player_notes": "  next: willow logs  ",
            "magic_loadout_spell_name": "blood_wave",
            "equipped_food": {"lobster": 1, "shark": 2},
            "equipped_arrows": "mithril_arrows",
            "food_eat_threshold_pct": 60,
            "boss_coin_day": 20260714,
            "boss_coin_kills_by_boss": {"demon_lord": 5, "void_sovereign": 2},
            "active_boss_repeat_index": 2,
            "active_boss_repeat_total": 5,
            "house": {
                "rooms": [{"x": 7, "y": 7, "w": 4, "h": 4, "floor": "dark"}],
                "placements": [{"item": "bed_default", "x": 30, "y": 30}],
                "storage": {"lamp": 2},
                "ground": "ground_1",
                "coord_scale": 2,
            },
            "house_draft": {
                "layout": {
                    "rooms": [{"x": 7, "y": 7, "w": 5, "h": 4, "floor": "brick"}],
                    "placements": [],
                    "storage": {},
                    "ground": "ground_2",
                    "coord_scale": 2,
                },
                "built_room_index": [0],
            },
            "house_blueprints": [
                {
                    "slot": 0,
                    "name": "Cozy",
                    "layout": {
                        "rooms": [{"x": 8, "y": 8, "w": 3, "h": 3, "floor": "dark"}],
                        "placements": [],
                        "storage": {},
                        "ground": "ground_1",
                        "coord_scale": 2,
                    },
                }
            ],
        },
        "pets": [],
        "questProgress": [],
        "farmingPatches": [{"patchNumber": 1, "cropType": "starfruit"}],
        "sessions": [
            {
                "session_id": "s1",
                "skill_name": "thieving",
                "activity_key": "bishop",
                "started_at": 1,
                "ends_at": 2,
                "frames": [],
                "completed": False,
                "is_worker_session": True,
                "worker_slot": 1,
                "efficiency_multiplier": 2.5,
            }
        ],
    }
    base.update(overrides)
    return base


class ParserTests(unittest.TestCase):
    def test_sig_is_known_and_not_an_unknown_field(self) -> None:
        raw = _save()
        issues = analyze_save(raw)
        self.assertFalse(any(i["code"] == "unknown_top_level" and i.get("field") == "sig" for i in issues))
        data = normalize_save(raw)
        self.assertTrue(data["meta"]["signed"])
        self.assertNotIn("sig", data["extensions"])

    def test_slayer_display_name_derived_from_enemy_key(self) -> None:
        data = normalize_save(_save())
        task = data["combat"]["slayer_task"]
        self.assertEqual(task["enemy_key"], "hellhound")
        self.assertEqual(task["display_name"], "Hellhound")
        self.assertEqual(data["combat"]["foretold_tasks"][0]["display_name"], "Goblin")

    def test_prestige_tower_workers_and_loadouts(self) -> None:
        data = normalize_save(_save())
        agility = next(s for s in data["skills"] if s["key"] == "agility")
        self.assertEqual(agility["prestige"], 3)
        self.assertEqual(data["tower"]["best_floor"], 86)
        self.assertEqual(data["workers"][0]["name"], "Ymir")
        self.assertEqual(data["loadouts"][0]["style"], "magic")
        self.assertEqual(data["character"]["title_name"], "Godslayer")
        self.assertEqual(data["character"]["notes"], "next: willow logs")
        self.assertTrue(data["sessions"][0]["is_worker"])
        self.assertEqual(data["farming"][0]["cropType"], "starfruit")

    def test_house_layout_draft_and_blueprints(self) -> None:
        data = normalize_save(_save())
        house = data["house"]
        self.assertIsNotNone(house)
        self.assertEqual(house["stats"]["room_count"], 1)
        self.assertEqual(house["ground"], "ground_1")
        self.assertEqual(house["placements"][0]["item"], "bed_default")
        self.assertEqual(house["placements"][0]["cell_x"], 15)
        self.assertEqual(house["storage"][0]["key"], "lamp")
        self.assertEqual(house["storage"][0]["qty"], 2)

        draft = data["house_draft"]
        self.assertIsNotNone(draft)
        self.assertEqual(draft["layout"]["rooms"][0]["floor"], "brick")
        self.assertEqual(draft["built_room_index"], [0])

        blueprints = data["house_blueprints"]
        self.assertEqual(len(blueprints), 1)
        self.assertEqual(blueprints[0]["name"], "Cozy")
        self.assertEqual(blueprints[0]["layout"]["stats"]["room_count"], 1)

    def test_combat_loadout(self) -> None:
        data = normalize_save(_save())
        loadout = data["combat"]["loadout"]
        self.assertTrue(loadout["has_data"])
        self.assertEqual(loadout["food_count"], 2)
        self.assertEqual(loadout["food_eat_threshold_pct"], 60)
        self.assertEqual(loadout["magic_spell"]["key"], "blood_wave")
        self.assertEqual(loadout["arrows"]["key"], "mithril_arrows")
        self.assertEqual(loadout["boss_coin_day_label"], "2026-07-14")
        self.assertEqual(len(loadout["boss_coin_kills"]), 2)
        self.assertTrue(loadout["boss_repeat"]["active"])
        self.assertEqual(loadout["boss_repeat"]["label"], "2/5")

    def test_combat_loadout_package1(self) -> None:
        snapshot = {
            "skill_name": "combat",
            "activity_key": "goblin_cave",
            "skill_display_name": "Goblin Cave",
            "potion_key": "ranging_potion",
            "spell_name": "blood_wave",
            "weapon_slot": "weapon_ranged",
            "equipped_snapshot": {"head": "slayer_helm", "body": "slayer_platebody"},
        }
        data = normalize_save(_save(
            flags={
                **_save()["flags"],
                "food_eat_order": "ascending",
                "xp_boost_expires_at": 9_999_999_999_000,
                "active_dungeon_repeat_index": 1,
                "active_dungeon_repeat_total": 5,
                "active_dungeon_repeat_snapshot": snapshot,
            },
        ))
        loadout = data["combat"]["loadout"]
        self.assertEqual(loadout["food_eat_order"], "ascending")
        self.assertTrue(loadout["dungeon_repeat"]["snapshot"]["has_data"])
        self.assertEqual(loadout["dungeon_repeat"]["snapshot"]["activity_name"], "Goblin Cave")
        self.assertEqual(loadout["dungeon_repeat"]["snapshot"]["potion"]["key"], "ranging_potion")
        self.assertEqual(len(loadout["dungeon_repeat"]["snapshot"]["equipped"]), 2)
        self.assertEqual(data["character"]["xp_boost_expires_at"], 9_999_999_999_000)

    def test_farming_guild_package2(self) -> None:
        data = normalize_save(_save(
            flags={
                **_save()["flags"],
                "magic_bean_planted": True,
                "last_fertilizer_key": "magic_ashes",
                "last_crop_by_patch": {"1": "cabbage", "2": "starfruit"},
                "monument_touch_day": 20260826,
                "divine_pity_misses": 2,
                "dwarven_pity_claims": 33,
                "guild_daily_tier_counts": {"mining:0": 4, "fishing:1": 6},
                "guild_quest_reset_levels": {"mining": 10, "agility": 3},
            },
        ))
        meta = data["farming_meta"]
        self.assertTrue(meta["magic_bean_planted"])
        self.assertEqual(meta["last_fertilizer_key"], "magic_ashes")
        self.assertEqual(len(meta["last_crops_by_patch"]), 2)
        self.assertEqual(data["monument"]["touch_day_label"], "2026-08-26")
        self.assertEqual(data["prayer"]["dwarven_pity_claims"], 33)
        self.assertTrue(data["guild_meta"]["has_data"])
        tiers = {row["key"]: row["count"] for row in data["guild_meta"]["daily_tier_counts"]}
        self.assertEqual(tiers["mining:0"], 4)
        self.assertEqual(tiers["fishing:1"], 6)

    def test_elder_isle_package3(self) -> None:
        data = normalize_save(_save(
            flags={
                **_save()["flags"],
                "elder_isle_unlocked": True,
                "on_elder_isle": True,
                "sea_serpent_defeated": True,
                "elder_skill_levels": {"mining": 45, "smithing": 30},
                "elder_skill_xp": {"mining": 100_000},
                "elder_craft_queue": ["elder_helm", "elder_boots"],
                "embedded_sigils": {"elder_helm": "sigil_of_power"},
                "elder_quests_completed": ["elder_intro", "elder_mine"],
                "heirloom_mirror_targets": {
                    "sess-1": {"mining": "heirloom_pickaxe", "fishing": "heirloom_fishing_rod"},
                },
            },
            inventory={"heirloom_pickaxe": 1},
        ))
        elder = data["elder_isle"]
        self.assertTrue(elder["unlocked"])
        self.assertTrue(elder["on_elder_isle"])
        self.assertEqual(elder["total_level"], 75)
        self.assertEqual(len(elder["craft_queue"]), 2)
        self.assertEqual(elder["embedded_sigils"][0]["sigil_key"], "sigil_of_power")
        self.assertEqual(len(elder["quests_completed"]), 2)
        mirror = data["heirlooms"]["mirror_sessions"][0]
        self.assertEqual(len(mirror["targets"]), 2)
        by_skill = {row["skill"]: row["item_key"] for row in mirror["targets"]}
        self.assertEqual(by_skill["mining"], "heirloom_pickaxe")

    def test_quest_resets_package4(self) -> None:
        data = normalize_save(_save(
            flags={
                **_save()["flags"],
                "daily_reset_hour": 8,
                "daily_quest_next_reset_at": 1_700_000_000_000,
                "weekly_quest_next_reset_at": 1_800_000_000_000,
                "guild_daily_next_reset_at": 1_750_000_000_000,
            },
        ))
        resets = data["quests"]["resets"]
        self.assertTrue(resets["has_data"])
        self.assertEqual(resets["daily_reset_hour"], 8)
        self.assertEqual(resets["daily_next_reset_at"], 1_700_000_000_000)
        self.assertEqual(resets["guild_daily_next_reset_at"], 1_750_000_000_000)

    def test_character_prefs_package5(self) -> None:
        data = normalize_save(_save(
            flags={
                **_save()["flags"],
                "character_created_at": 1_600_000_000_000,
                "shop_keep_one_of_each": True,
                "backup_folder_uri": "content://backup",
                "backup_frequency": "daily",
                "backup_count": 3,
                "last_backup_at": 1_700_000_000_000,
                "last_backup_ok": False,
                "last_backup_error": "disk full",
                "carnival_tab": 2,
                "carnival_difficulties": {"ring_toss": "hard", "shell_game": "easy"},
            },
        ))
        c = data["character"]
        self.assertEqual(c["character_created_at"], 1_600_000_000_000)
        self.assertTrue(c["shop_keep_one_of_each"])
        backup = data["game_backup"]
        self.assertTrue(backup["enabled"])
        self.assertEqual(backup["frequency"], "daily")
        self.assertEqual(backup["last_error"], "disk full")
        carnival = data["carnival"]
        self.assertEqual(carnival["tab_key"], "prize_shop")
        self.assertEqual(len(carnival["difficulty_settings"]), 2)

    def test_ui_preferences_feintuning(self) -> None:
        data = normalize_save(_save(
            flags={
                **_save()["flags"],
                "theme_preference": "light",
                "compact_numbers": True,
                "font_scale": 1.25,
            },
        ))
        prefs = data["preferences"]
        self.assertEqual(prefs["theme"], "light")
        self.assertTrue(prefs["compact_numbers"])
        self.assertAlmostEqual(prefs["font_scale"], 1.25)

    def test_prestige_talent_tree(self) -> None:
        data = normalize_save(_save())
        prestige = data["prestige"]
        self.assertEqual(prestige["player_race"], "human")
        agility = next(s for s in prestige["skills"] if s["key"] == "agility")
        self.assertEqual(agility["prestige_count"], 3)
        self.assertEqual(agility["points_earned"], 9)
        self.assertEqual(agility["points_spent"], 2)
        self.assertEqual(agility["points_unspent"], 7)
        endurance = next(p for p in agility["paths"] if p["key"] == "endurance")
        owned = next(n for n in endurance["nodes"] if n["id"] == "agility_endurance_1")
        self.assertTrue(owned["owned"])
        xp_path = next(p for p in agility["paths"] if p["key"] == "xp")
        self.assertTrue(xp_path["auto"])
        self.assertTrue(all(n["owned"] for n in xp_path["nodes"][:3]))
        self.assertTrue(any(e["effect"] == "xp_pct" for e in agility["effects"]))

    def test_legacy_save_without_new_fields_still_works(self) -> None:
        data = normalize_save({
            "exported_at": 1,
            "coins": 5,
            "skillLevels": {"mining": 2},
            "skillXp": {"mining": 10},
            "inventory": {"iron_ore": 1},
            "flags": {"character_name": "Old"},
        })
        self.assertEqual(data["character"]["name"], "Old")
        self.assertEqual(data["tower"]["best_floor"], 0)
        self.assertEqual(data["workers"], [])
        self.assertIsNone(data["house"])
        self.assertIsNone(data["house_draft"])
        self.assertEqual(data["house_blueprints"], [])
        self.assertEqual(data["prestige"]["skills"], [])
        self.assertFalse(data["meta"]["signed"])
        mining = data["skills"][0]
        self.assertEqual(mining["prestige"], 0)

    def test_new_item_categories(self) -> None:
        self.assertEqual(categorize_item("slayer_helm"), "Armor")
        self.assertEqual(categorize_item("mithril_pickaxe"), "Tools")
        self.assertEqual(categorize_item("staff_of_fire"), "Magic")
        self.assertEqual(categorize_item("archers_ring"), "Gems & Jewelry")
        self.assertEqual(categorize_item("magic_herb"), "Herbs")
        self.assertEqual(categorize_item("oak_bookshelf"), "Construction")
        self.assertEqual(categorize_item("mithril_axe"), "Tools")
        self.assertEqual(categorize_item("iron_battleaxe"), "Melee Weapons")
        self.assertEqual(categorize_item("abyssal_whip"), "Melee Weapons")
        self.assertEqual(categorize_item("maple_dresser"), "Construction")
        self.assertEqual(categorize_item("manta_ray"), "Raw Food")
        self.assertEqual(categorize_item("crab"), "Raw Food")
        self.assertEqual(categorize_item("sea_turtle"), "Raw Food")
        self.assertEqual(categorize_item("void_lotus"), "Herbs")
        self.assertEqual(categorize_item("heirloom_pickaxe"), "Heirlooms")

    def test_v148_features(self) -> None:
        data = normalize_save(_save(
            inventory={"heirloom_pickaxe": 1, "iron_ore": 10},
            flags={
                **_save()["flags"],
                "session_queue": [{
                    "skill_name": "mining",
                    "activity_key": "iron_ore",
                    "qty": 5,
                    "estimated_duration_ms": 125_000,
                    "estimated_xp_gain": 250,
                }],
                "hired_mercenaries": [{"merc_id": "blacksmith_boris", "expires_at": 9_999_999_999_000}],
                "heirloom_xp": {"heirloom_pickaxe": 42_000},
                "locked_items": ["iron_ore"],
                "bulk_sell_receipts": [{
                    "at_ms": 1_700_000_000_000,
                    "coins": 500,
                    "items": {"iron_ore": 50},
                }],
                "seasonal_boss_tokens_today": 3,
                "seasonal_boss_token_day": 20260824,
                "seasonal_market_purchases": {"sunspire_firewood": 2},
                "seasonal_reward_tiers_claimed": {"sunspire_solstice_2026": [1, 3]},
            },
        ))
        queue = data["session_queue"][0]
        self.assertEqual(queue["estimated_duration_ms"], 125_000)
        self.assertEqual(queue["estimated_xp_gain"], 250)
        self.assertEqual(data["mercenaries"][0]["id"], "blacksmith_boris")
        self.assertEqual(data["heirlooms"]["items"][0]["xp"], 42_000)
        self.assertEqual(data["heirlooms"]["items"][0]["skill"], "mining")
        iron = next(i for i in data["inventory"] if i["key"] == "iron_ore")
        pickaxe = next(i for i in data["inventory"] if i["key"] == "heirloom_pickaxe")
        self.assertTrue(iron["locked"])
        self.assertTrue(pickaxe["heirloom"])
        self.assertEqual(data["bulk_sell_receipts"][0]["coins"], 500)
        seasonal = data["seasonal"]
        self.assertEqual(seasonal["boss_tokens_today"], 3)
        self.assertEqual(seasonal["boss_token_day_label"], "2026-08-24")
        self.assertEqual(seasonal["market_purchases"][0]["qty"], 2)
        self.assertEqual(seasonal["reward_tiers_claimed"]["sunspire_solstice_2026"], [1, 3])

    def test_v2_3_endgame_systems(self) -> None:
        data, issues = parse_save_file(Path(__file__).parent / "fixtures" / "save_v2_3.json")
        self.assertFalse([i for i in issues if i["level"] == "error"])

        enchanting = data["enchanting"]
        scimitar = next(i for i in enchanting["items"] if i["key"] == "dragon_scimitar")
        self.assertTrue(scimitar["equipped"])
        self.assertEqual(scimitar["lines"][0]["quality_key"], "perfect")
        self.assertEqual(scimitar["lines"][0]["effect_labels"]["en"], "+{value}% Power")
        self.assertEqual(scimitar["lines"][1]["quality_key"], "steady")
        self.assertEqual(enchanting["pending"]["line"]["effect"], "defense")
        self.assertEqual(enchanting["line_count"], 3)

        self.assertEqual(data["gear_presets"][0]["name"], "Raid melee")

        ach = data["achievements"]
        by_id = {e["id"]: e for e in ach["entries"]}
        self.assertTrue(by_id["total_50"]["earned"])
        self.assertFalse(by_id["total_100"]["earned"])
        self.assertTrue(by_id["cursed"]["hidden"])
        self.assertTrue(by_id["retired_achievement"]["earned"])
        self.assertEqual(ach["hidden_earned_count"], 1)
        self.assertGreater(ach["total_count"], 40)
        self.assertEqual({s["key"] for s in ach["lifetime_stats"]}, {"deaths", "bones_buried"})

        raids = data["raids"]
        kills = {b["key"]: b["kills"] for b in raids["bosses"]}
        self.assertEqual(kills["obsidian_colossus"], 7)
        self.assertEqual(raids["total_kills"], 9)
        self.assertEqual(raids["mercenaries"][0]["name"], "Bran the Sellsword")

        siege = data["siege"]
        self.assertTrue(siege["enabled"])
        self.assertEqual((siege["wins"], siege["losses"], siege["best_threat"]), (8, 2, 11))
        self.assertTrue(siege["warband"]["warlord"])
        self.assertEqual(siege["warband"]["faction_names"]["en"], "The Restless Dead")
        self.assertFalse(siege["history"][0]["held"])  # newest first
        self.assertEqual(siege["guard_pet_name"], "Dragon Whelp")
        logs = next(s for s in siege["loadout"] if s["slot"] == "logs")
        self.assertEqual(logs["name"], "Yew Log")

        pet = data["pets"][0]
        self.assertEqual((pet["name"], pet["level"]), ("Dragon Whelp", 99))
        self.assertEqual(data["pet_arena"]["wins"], 17)
        self.assertEqual(data["story"]["unread_count"], 1)
        self.assertEqual(data["character"]["island_name"], "Brightholm")
        self.assertEqual(data["tower"]["attack_bonus"], 4)
        self.assertEqual(data["farming_meta"]["hoed_plots"], 3)
        enchant_skill = next(s for s in data["skills"] if s["key"] == "enchanting")
        self.assertEqual(enchant_skill["level"], 64)

    def test_v2_4_trials_tempering_blueprints(self) -> None:
        data, issues = parse_save_file(Path(__file__).parent / "fixtures" / "save_v2_4.json")
        self.assertFalse([i for i in issues if i["level"] in {"error", "warning"}])

        trials = data["trials"]
        self.assertTrue(trials["has_data"])
        farm, imp, goblin = trials["ladder"][:3]
        self.assertEqual((farm["key"], farm["clears"], farm["mark"]), ("hard_farm", 30, True))
        self.assertEqual(farm["name"], "Farm")
        self.assertTrue(imp["unlocked"])
        self.assertFalse(imp["mark"])
        self.assertFalse(goblin["unlocked"])
        self.assertEqual(len(trials["ladder"]), 12)
        self.assertEqual(trials["marks_earned"], 1)

        scimitar = next(t for t in trials["tempered"] if t["key"] == "dragon_scimitar")
        self.assertEqual((scimitar["tier"], scimitar["tier_label"], scimitar["bonus_pct"]), (3, "III", 30))
        self.assertEqual((scimitar["gem"], scimitar["gem_stat"], scimitar["gem_amount"]), ("jade", "attack", 6))

        demon = next(a for a in trials["awakened"] if a["key"] == "awakened_demon_lord")
        self.assertEqual(demon["kills"], 3)
        self.assertTrue(demon["item_crafted"])

        bp = data["blueprints"]
        self.assertEqual(bp["blueprints"][0]["name"], "Oak bows")
        run = next(r for r in bp["runs"] if r["id"] == "r1")
        self.assertEqual((run["status"], run["owner_worker"], run["made"], run["target"]), ("paused", 1, 40, 100))
        self.assertEqual(run["current_step"]["skill"], "fletching")

    def test_v2_4_3_blueprint_catalyst_and_byproducts(self) -> None:
        data, issues = parse_save_file(Path(__file__).parent / "fixtures" / "save_v2_4.json")
        self.assertFalse([i for i in issues if i["code"] == "unknown_feature"])
        bp = data["blueprints"]
        cosmic = next(b for b in bp["blueprints"] if b["id"] == "bp2")
        self.assertEqual(cosmic["steps"][1]["catalyst"], "magic_ashes")
        self.assertIsNone(cosmic["steps"][0]["catalyst"])
        run = next(r for r in bp["runs"] if r["id"] == "r2")
        self.assertEqual((run["step_made"], run["step_plan"]), (320, 500))
        gems = {(g["key"], g["made"], g["target"]) for g in run["byproducts"]}
        self.assertEqual(gems, {("sapphire", 3, 5), ("ruby", 0, 2)})

    def test_v2_5_hats_and_repeat_stopped(self) -> None:
        data, issues = parse_save_file(Path(__file__).parent / "fixtures" / "save_v2_5.json")
        self.assertFalse([i for i in issues if i["level"] in {"error", "warning"}])
        hats = data["hats"]
        self.assertEqual((hats["owned_count"], hats["crown_count"]), (2, 21))
        self.assertEqual(hats["worn"], "crown_kraken")
        self.assertEqual(hats["worn_names"]["en"], "Kraken Crown")
        self.assertEqual(hats["worn_names"]["de"], "Kraken-Krone")
        awakened = next(c for c in hats["crowns"] if c["id"] == "crown_awakened_demon_lord")
        self.assertTrue(awakened["owned"])
        self.assertEqual(awakened["names"]["en"], "Awakened Demon Lord Crown")
        self.assertFalse(hats["tower_crown"])
        stopped = data["repeat_stopped"]
        self.assertEqual((stopped["dungeon_runs"], stopped["boss_fights"]), (2, 0))

    def test_hats_before_first_choice_use_show_crown(self) -> None:
        flags = {**_save()["flags"], "tower_best_floor": 1000, "show_crown": True}
        data = normalize_save(_save(flags=flags))
        self.assertTrue(data["hats"]["tower_crown"])
        self.assertEqual(data["hats"]["worn"], "tower_crown")
        data = normalize_save(_save(flags={**flags, "show_crown": False}))
        self.assertIsNone(data["hats"]["worn"])

    def test_unknown_blueprint_field_reported_as_info(self) -> None:
        state = {"blueprints": [{"id": "b", "name": "x", "steps": [{"skill": "mining", "activity_key": "a", "glow": 1}]}],
                 "runs": {}}
        issues = analyze_save(_save(feature_state={"blueprints": state}))
        fields = [i["field"] for i in issues if i["code"] == "unknown_feature"]
        self.assertEqual(fields, ["feature_state.blueprints.BlueprintStep.glow"])

    def test_unknown_feature_state_reported_as_info(self) -> None:
        issues = analyze_save(_save(feature_state={"hard_mode": {"clears": {}, "new_thing": 1}, "future": {}}))
        fields = sorted(i["field"] for i in issues if i["code"] == "unknown_feature")
        self.assertEqual(fields, ["feature_state.future", "feature_state.hard_mode.new_thing"])

    def test_save_without_feature_state_still_parses(self) -> None:
        data = normalize_save(_save())
        self.assertFalse(data["trials"]["has_data"])
        self.assertFalse(data["blueprints"]["has_data"])

    def test_unknown_flag_reported_as_info(self) -> None:
        issues = analyze_save(_save(flags={**_save()["flags"], "brand_new_feature": 1}))
        unknown = [i for i in issues if i["code"] == "unknown_flag"]
        self.assertEqual([i["field"] for i in unknown], ["flags.brand_new_feature"])
        self.assertEqual(unknown[0]["level"], "info")

    def test_real_export_if_present(self) -> None:
        path = Path(__file__).parent / ".tmp" / "fantasyidler_save (20).json"
        if not path.is_file():
            self.skipTest("sample export not present")
        data, issues = parse_save_file(path)
        self.assertFalse(any(i["level"] == "error" for i in issues))
        self.assertFalse(any(i["code"] == "unknown_top_level" for i in issues))
        self.assertTrue(data["meta"]["signed"])
        self.assertGreater(data["tower"]["best_floor"], 0)
        self.assertTrue(any(s["prestige"] for s in data["skills"]))
        self.assertEqual(data["combat"]["slayer_task"]["display_name"], "Hellhound")
        self.assertGreaterEqual(len(data["workers"]), 1)
        self.assertGreaterEqual(len(data["loadouts"]), 1)
        cats = {i["category"] for i in data["inventory"]}
        self.assertIn("Tools", cats)
        self.assertIn("Herbs", cats)


if __name__ == "__main__":
    unittest.main()
