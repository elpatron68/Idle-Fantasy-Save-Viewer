"""Save validation and import issue reporting."""

from __future__ import annotations

from typing import Any

# Known top-level fields (viewer baseline) – new fields are OK, reported as info.
KNOWN_TOP_LEVEL_KEYS = frozenset({
    "skillLevels", "skillXp", "inventory", "equipped", "flags", "pets", "coins",
    "questProgress", "farmingPatches", "sessions", "exported_at", "sig", "feature_state",
})

IMPORTANT_TOP_LEVEL_KEYS = frozenset({
    "skillLevels", "skillXp", "inventory", "flags",
})

# PlayerFlags keys (see game_data/save_schema.json, synced from upstream PlayerModels.kt).
# HANDLED: parsed and shown by the viewer (parser.py reads each one).
# IGNORED: app-only UI toggles, cosmetics, migration markers and transient state.
# A flag outside both sets is reported as "unknown_flag" (info) on import, and
# test_save_schema.py fails when upstream adds a key that is in neither set.
HANDLED_FLAG_KEYS = frozenset({
    "show_crown",
    "active_blessing_expires_at", "active_blessing_key", "active_boss_repeat_index",
    "active_boss_repeat_snapshot", "active_boss_repeat_total", "active_dungeon_repeat_index",
    "active_dungeon_repeat_snapshot", "active_dungeon_repeat_total", "active_potion_key",
    "active_slayer_task", "active_spell", "active_weapon_slot", "armor_loadouts",
    "backup_count", "backup_folder_uri", "backup_frequency", "boss_coin_day",
    "boss_coin_kills_by_boss", "bulk_sell_receipts", "carnival_difficulties",
    "carnival_hammer_strike_cooldown_at", "carnival_higher_lower_cooldown_at",
    "carnival_item_appraisal_cooldown_at", "carnival_potion_sequence_cooldown_at",
    "carnival_ring_toss_cooldown_at", "carnival_shell_game_cooldown_at", "carnival_tab",
    "character_created_at", "character_gender", "character_name", "character_race",
    "compact_numbers", "current_hp", "daily_quest_claimed", "daily_quest_generated_at",
    "daily_quest_ids", "daily_quest_next_reset_at", "daily_quest_progress", "daily_reset_hour",
    "divine_pity_misses", "dungeon_last_run_stats", "dungeon_runs", "dwarven_pity_claims",
    "elder_craft_queue", "elder_isle_unlocked", "elder_isle_welcomed", "elder_quests_completed",
    "elder_skill_levels", "elder_skill_xp", "embedded_sigils", "enchantments", "enemy_kills",
    "equipped_arrows", "equipped_food", "equipped_runes", "equipped_title",
    "expedition_pity_runs", "farming_fertilizer", "font_scale", "food_eat_order",
    "food_eat_threshold_pct", "foretelled_tasks", "gear_presets", "guild_daily_claimed",
    "guild_daily_generated_at", "guild_daily_ids", "guild_daily_next_reset_at",
    "guild_daily_progress", "guild_daily_tier_counts", "guild_quest_reset_levels",
    "guild_reputation", "heirloom_mirror_targets", "heirloom_xp", "hidden_achievements",
    "hired_mercenaries", "hired_worker", "hired_worker_2", "hoed_plots", "house",
    "house_blueprints", "house_draft", "ironman", "ironman_race_locked", "island_name",
    "last_backup_at", "last_backup_error", "last_backup_ok", "last_crop_by_patch",
    "last_fertilizer_key", "last_seen_version_code", "lifetime_stats", "locked_items",
    "magic_bean_planted", "magic_loadout_spell_name", "monument_fund", "monument_tier",
    "monument_touch_day", "on_elder_isle", "pending_enchant", "pending_slayer_dungeon_key",
    "pending_slayer_dungeon_name", "pet_arena_banked", "pet_arena_run_key",
    "pet_arena_run_left", "pet_arena_starter", "pet_arena_wins", "pet_badges",
    "pet_challenge_team", "pet_team", "pet_ultimate_wins", "player_notes",
    "plot_hoeing_ends_at", "plot_hoeing_started_at", "prestige_last_respec_at",
    "prestige_nodes", "prestige_points_earned", "prestige_xp_boosts", "race_last_changed_at",
    "ranged_loadout_arrow_key", "recent_sessions", "sea_serpent_defeated",
    "seasonal_banners_earned", "seasonal_boss_token_day", "seasonal_boss_tokens_today",
    "seasonal_bounty_daily_stamp", "seasonal_bounty_event_id", "seasonal_bounty_next_reset_at",
    "seasonal_bounty_progress", "seasonal_bounty_slot_cooldown", "seasonal_bounty_slots",
    "seasonal_market_purchases", "seasonal_minigame_cooldown_at", "seasonal_minigame_easy_mode",
    "seasonal_reward_tiers_claimed", "seasonal_tokens_by_event", "seen_item_keys",
    "session_queue", "shop_keep_one_of_each", "siege_best_threat", "siege_guard_pet",
    "siege_guardian_earned", "siege_history", "siege_last_collected_at",
    "siege_last_sighted_day", "siege_loadout", "siege_losses", "siege_steady_holds",
    "siege_threat", "siege_warband", "siege_warlords_slain", "siege_wins", "sieges_off",
    "skill_prestige", "skilling_dungeon_notes", "slayer_points", "story_chapter",
    "story_counters", "story_delivered", "story_read", "story_started", "theme_preference",
    "tower_attack_bonus", "tower_best_floor", "tower_coin_bonus_pct", "tower_current_floor",
    "tower_defense_bonus", "tower_hp_bonus", "tower_milestones", "tower_xp_bonus_pct",
    "town_building_tiers", "unlocked_dungeons", "unlocked_titles", "weekly_bonus_claimed",
    "weekly_quest_claimed", "weekly_quest_generated_at", "weekly_quest_ids",
    "weekly_quest_next_reset_at", "weekly_quest_progress", "xp_boost_expires_at",
    "xp_boost_last_purchase_at",
})

IGNORED_FLAG_KEYS = frozenset({
    "battery_prompt_shown", "character_beard_color", "character_beard_style",
    "character_eye_style", "character_hair_color", "character_hair_style",
    "character_setup_done", "character_skin_tone", "collapsible_town_grid",
    "guild_cape_backfill_done", "guild_daily_migration_done", "hidden_announced",
    "hide_completed_quests", "island_name_asked", "pet_arena_queue", "pet_auto_feed",
    "pet_treat_order", "pet_treats_excluded", "prestige_points_migrated", "profile_layout",
    "seasonal_banner_reshown_event_id", "show_character_viewer",
    "show_journal_button", "show_monument_touch_indicator", "show_prestige_notifications",
    "show_quest_dots", "show_recent_activity_log", "show_seasonal_events",
    "show_session_end_time", "show_stats_bar", "siege_last_replay", "skill_color_mode",
    "story_popup_queue", "story_popups", "story_prompt_pending", "story_tab_visible",
    "swipe_between_tabs", "town_grid_expanded",
})

KNOWN_FLAG_KEYS = HANDLED_FLAG_KEYS | IGNORED_FLAG_KEYS

# feature_state (app v2.4+): one JSON object per feature key, see FeatureState.kt upstream.
# Every field listed here is parsed by parser.py; unknown keys/fields are import notes.
KNOWN_FEATURE_FIELDS: dict[str, frozenset[str]] = {
    "hard_mode": frozenset({"clears", "runs", "marks", "best_kills", "tempers", "sockets", "awakened"}),
    "blueprints": frozenset({"blueprints", "runs"}),
    "hats": frozenset({"owned", "equipped", "chosen"}),
    "repeat_stopped": frozenset({"dungeon_runs", "boss_fights"}),
}

# Nested classes inside a feature (save_schema.json "feature_classes"). HANDLED fields are read
# by parser.py; IGNORED ones are the app's internal bookkeeping for running work.
HANDLED_FEATURE_CLASS_FIELDS: dict[str, dict[str, frozenset[str]]] = {
    "blueprints": {
        "Blueprint": frozenset({"id", "name", "steps", "from_stock"}),
        "BlueprintRun": frozenset({
            "name", "owner", "status", "pause_reason", "pause_detail", "target", "plan",
            "produced", "extra_plan", "extra_produced", "step_index", "steps", "use_stock",
            "is_elder",
        }),
        "BlueprintStep": frozenset({"skill", "activity_key", "catalyst"}),
    },
}
IGNORED_FEATURE_CLASS_FIELDS: dict[str, dict[str, frozenset[str]]] = {
    "blueprints": {
        "BlueprintRun": frozenset({
            "id", "blueprint_id", "from_stock", "stash", "stash_consumed", "step_stash_taken",
            "step_bag_taken", "current_session_id", "held_session_ids", "clock_at",
        }),
    },
}


def known_feature_class_fields(feature: str, class_name: str) -> frozenset[str]:
    return (
        HANDLED_FEATURE_CLASS_FIELDS.get(feature, {}).get(class_name, frozenset())
        | IGNORED_FEATURE_CLASS_FIELDS.get(feature, {}).get(class_name, frozenset())
    )

Issue = dict[str, Any]


def issue(
    level: str,
    code: str,
    message: str,
    field: str | None = None,
    params: dict[str, Any] | None = None,
) -> Issue:
    out: Issue = {"level": level, "code": code, "message": message, "field": field}
    if params:
        out["params"] = params
    return out


def has_errors(issues: list[Issue]) -> bool:
    return any(i["level"] == "error" for i in issues)


def analyze_save(raw: Any, nested_parse_failures: list[str] | None = None) -> list[Issue]:
    """Structural checks before normalization."""
    issues: list[Issue] = []

    if not isinstance(raw, dict):
        issues.append(issue(
            "error", "invalid_root",
            "The file is not a JSON object – not a valid Idle Fantasy backup.",
        ))
        return issues

    if not raw:
        issues.append(issue("error", "empty_save", "The save file is empty."))
        return issues

    present = set(raw.keys())
    for key in sorted(present - KNOWN_TOP_LEVEL_KEYS):
        issues.append(issue(
            "info", "unknown_top_level",
            f'Unknown field in backup: "{key}" (added by a game update?).',
            field=key,
            params={"field": key},
        ))

    flags = raw.get("flags")
    if isinstance(flags, dict):
        for key in sorted(set(map(str, flags)) - KNOWN_FLAG_KEYS):
            issues.append(issue(
                "info", "unknown_flag",
                f'Unknown game flag: "{key}" (added by a game update? not shown yet).',
                field=f"flags.{key}",
                params={"field": key},
            ))

    features = raw.get("feature_state")
    if isinstance(features, dict):
        for key in sorted(map(str, features)):
            known_fields = KNOWN_FEATURE_FIELDS.get(key)
            if known_fields is None:
                issues.append(issue(
                    "info", "unknown_feature",
                    f'Unknown game feature data: "{key}" (added by a game update? not shown yet).',
                    field=f"feature_state.{key}",
                    params={"field": key},
                ))
                continue
            value = features.get(key)
            for sub in sorted(set(map(str, value)) - known_fields) if isinstance(value, dict) else []:
                issues.append(issue(
                    "info", "unknown_feature",
                    f'Unknown game feature data: "{key}.{sub}" (added by a game update? not shown yet).',
                    field=f"feature_state.{key}.{sub}",
                    params={"field": f"{key}.{sub}"},
                ))
            if key == "blueprints" and isinstance(value, dict):
                _check_blueprint_fields(value, issues)

    for key in sorted(IMPORTANT_TOP_LEVEL_KEYS - present):
        issues.append(issue(
            "warning", "missing_field",
            f'Expected field missing: "{key}" – related data will be shown empty.',
            field=key,
            params={"field": key},
        ))

    for field in nested_parse_failures or []:
        issues.append(issue(
            "warning", "nested_json_invalid",
            f'Field "{field}" could not be read as JSON – raw value ignored.',
            field=field,
            params={"field": field},
        ))

    _check_dict_field(raw, "skillLevels", issues)
    _check_dict_field(raw, "skillXp", issues)
    _check_dict_field(raw, "inventory", issues)
    _check_dict_field(raw, "equipped", issues)
    _check_dict_field(raw, "flags", issues)
    if raw.get("feature_state") not in ("", None):
        _check_dict_field(raw, "feature_state", issues)
    _check_list_field(raw, "questProgress", issues)
    _check_list_field(raw, "farmingPatches", issues)
    _check_list_field(raw, "sessions", issues)

    if "coins" in raw and not _is_number(raw["coins"]):
        issues.append(issue(
            "warning", "invalid_coins",
            'Field "coins" is not numeric.',
            field="coins",
        ))

    if "exported_at" in raw and not _is_number(raw["exported_at"]):
        issues.append(issue(
            "warning", "invalid_exported_at",
            'Field "exported_at" is not a valid timestamp.',
            field="exported_at",
        ))
    elif "exported_at" not in raw:
        issues.append(issue(
            "warning", "missing_exported_at",
            "No export timestamp – history comparisons may be inaccurate.",
            field="exported_at",
        ))

    skill_levels = raw.get("skillLevels")
    skill_xp = raw.get("skillXp")
    if isinstance(skill_levels, dict) and isinstance(skill_xp, dict):
        only_levels = set(skill_levels) - set(skill_xp)
        only_xp = set(skill_xp) - set(skill_levels)
        if only_levels:
            examples = ", ".join(sorted(only_levels)[:3])
            issues.append(issue(
                "info", "skill_xp_mismatch",
                f"{len(only_levels)} skill(s) without XP entry (e.g. {examples}).",
                field="skillXp",
                params={"count": len(only_levels), "examples": examples},
            ))
        if only_xp:
            issues.append(issue(
                "info", "skill_level_mismatch",
                f"{len(only_xp)} XP entries without skill level.",
                field="skillLevels",
                params={"count": len(only_xp)},
            ))

    return issues


def _check_blueprint_fields(state: dict, issues: list[Issue]) -> None:
    """Report fields inside saved blueprints, runs and steps the viewer does not know."""
    unknown: set[str] = set()

    def check(obj: Any, class_name: str) -> None:
        if isinstance(obj, dict):
            known = known_feature_class_fields("blueprints", class_name)
            unknown.update(f"{class_name}.{k}" for k in map(str, obj) if k not in known)

    for bp in state.get("blueprints") or []:
        check(bp, "Blueprint")
        for step in (bp.get("steps") or []) if isinstance(bp, dict) else []:
            check(step, "BlueprintStep")
    runs = state.get("runs")
    for run in runs.values() if isinstance(runs, dict) else []:
        check(run, "BlueprintRun")
        for step in (run.get("steps") or []) if isinstance(run, dict) else []:
            check(step, "BlueprintStep")
    for name in sorted(unknown):
        issues.append(issue(
            "info", "unknown_feature",
            f'Unknown game feature data: "blueprints.{name}" (added by a game update? not shown yet).',
            field=f"feature_state.blueprints.{name}",
            params={"field": f"blueprints.{name}"},
        ))


def _check_dict_field(raw: dict, field: str, issues: list[Issue]) -> None:
    if field not in raw:
        return
    value = raw[field]
    if value is None:
        return
    if isinstance(value, str):
        issues.append(issue(
            "warning", "unparsed_nested_json",
            f'Field "{field}" is still a text string – JSON content could not be read.',
            field=field,
            params={"field": field},
        ))
    elif not isinstance(value, dict):
        issues.append(issue(
            "warning", "invalid_type",
            f'Field "{field}" has unexpected type ({type(value).__name__}).',
            field=field,
            params={"field": field, "type": type(value).__name__},
        ))


def _check_list_field(raw: dict, field: str, issues: list[Issue]) -> None:
    if field not in raw:
        return
    value = raw[field]
    if value is None:
        return
    if isinstance(value, str):
        issues.append(issue(
            "warning", "unparsed_nested_json",
            f'Field "{field}" is still a text string – JSON content could not be read.',
            field=field,
            params={"field": field},
        ))
    elif not isinstance(value, list):
        issues.append(issue(
            "warning", "invalid_type",
            f'Field "{field}" has unexpected type ({type(value).__name__}).',
            field=field,
            params={"field": field, "type": type(value).__name__},
        ))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)
