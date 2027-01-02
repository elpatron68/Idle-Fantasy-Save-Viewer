"""Parse and normalize Idle Fantasy Android save files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import endgame_data
from categories import categorize_item
from heirloom_data import heirloom_skill, is_heirloom_item
from house_data import house_ground_name, house_item_meta, house_item_name, house_max_rooms
from prestige_data import build_prestige_bundle
from validation import Issue, analyze_save, has_errors, issue


class SaveParseError(Exception):
    """Save cannot be imported."""

    def __init__(self, message: str, issues: list[Issue] | None = None):
        super().__init__(message)
        self.issues = issues or []


def _maybe_parse_json(value: Any, field_path: str, failures: list[str]) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                failures.append(field_path)
                return value
    return value


def _deep_parse(obj: Any, path: str = "", failures: list[str] | None = None) -> Any:
    failures = failures if failures is not None else []
    if isinstance(obj, dict):
        return {
            k: _deep_parse(_maybe_parse_json(v, f"{path}.{k}" if path else k, failures), f"{path}.{k}" if path else k, failures)
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [
            _deep_parse(_maybe_parse_json(v, f"{path}[{i}]", failures), f"{path}[{i}]", failures)
            for i, v in enumerate(obj)
        ]
    return obj


def _ensure_dict(value: Any, field: str, issues: list[Issue]) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    issues.append(issue(
        "warning", "coerced_empty_dict",
        f'Field "{field}" is not an object – treated as empty.',
        field=field,
        params={"field": field},
    ))
    return {}


def _ensure_list(value: Any, field: str, issues: list[Issue]) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    issues.append(issue(
        "warning", "coerced_empty_list",
        f'Field "{field}" is not a list – skipped.',
        field=field,
        params={"field": field},
    ))
    return []


def _safe_int(value: Any, field: str, issues: list[Issue], default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        issues.append(issue(
            "warning", "invalid_number",
            f'Invalid number in "{field}".',
            field=field,
            params={"field": field, "detail": ""},
        ))
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        issues.append(issue(
            "warning", "invalid_number",
            f'Invalid number in "{field}": {value!r}.',
            field=field,
            params={"field": field, "detail": f": {value!r}"},
        ))
        return default


def xp_for_level(level: int) -> int:
    if level <= 1:
        return 0
    total = 0
    for lv in range(1, level):
        total += int(lv + 300 * (2 ** (lv / 7.0)))
    return total // 4


def level_for_xp(xp: int, max_level: int = 99) -> int:
    level = 1
    while level < max_level and xp >= xp_for_level(level + 1):
        level += 1
    return level


def xp_to_next_level(level: int, xp: int) -> dict[str, int | float]:
    current_threshold = xp_for_level(level)
    next_threshold = xp_for_level(level + 1)
    span = max(next_threshold - current_threshold, 1)
    progress = max(0, min(xp - current_threshold, span))
    return {
        "xp_in_level": progress,
        "xp_needed": span,
        "progress_pct": round(100 * progress / span, 1),
    }


def format_item_name(key: str) -> str:
    return str(key).replace("_", " ").title()


def format_key(key: str) -> str:
    return str(key).replace("_", " ").title()


def _normalize_slayer_task(task: Any) -> dict[str, Any] | None:
    """Upstream dropped display_name; derive it from enemy_key when missing."""
    if not isinstance(task, dict):
        return None
    enemy_key = str(task.get("enemy_key") or "")
    display = task.get("display_name")
    if not display:
        display = format_key(enemy_key) if enemy_key else None
    return {
        "enemy_key": enemy_key or None,
        "display_name": display,
        "target_kills": int(task.get("target_kills") or 0),
        "kills_completed": int(task.get("kills_completed") or 0),
        "xp_per_kill": int(task.get("xp_per_kill") or 0),
        "task_points": int(task.get("task_points") or 0),
    }


def _normalize_worker(raw: Any, slot: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    tier = raw.get("tier")
    queue = raw.get("session_queue")
    return {
        "slot": slot,
        "tier": tier,
        "tier_name": format_key(str(tier)) if tier else None,
        "name": raw.get("daily_name"),
        "queue": queue if isinstance(queue, list) else [],
    }


def _normalize_loadouts(raw: Any, issues: list[Issue]) -> list[dict[str, Any]]:
    loadouts_raw = _ensure_dict(raw, "flags.armor_loadouts", issues)
    result = []
    for style, slots in loadouts_raw.items():
        if not isinstance(slots, dict):
            continue
        items = []
        for slot, item_key in slots.items():
            items.append({
                "slot": str(slot),
                "slot_name": format_key(str(slot)),
                "key": item_key,
                "name": format_item_name(str(item_key)) if item_key else None,
            })
        result.append({
            "style": str(style),
            "style_name": format_key(str(style)),
            "items": items,
        })
    return result


def _format_boss_coin_day(day: int) -> str | None:
    if day <= 0:
        return None
    text = str(day)
    if len(text) == 8 and text.isdigit():
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]}"
    return text


def _normalize_repeat_progress(index: Any, total: Any, label: str, issues: list[Issue]) -> dict[str, Any]:
    idx = _safe_int(index, f"flags.{label}_index", issues)
    tot = _safe_int(total, f"flags.{label}_total", issues)
    active = tot > 0 and idx > 0
    return {
        "index": idx,
        "total": tot,
        "active": active,
        "label": f"{idx}/{tot}" if tot > 0 else None,
    }


def _optional_loadout_item(key: Any, field: str, issues: list[Issue]) -> dict[str, Any] | None:
    if key is None or key == "":
        return None
    text = str(key)
    return {"key": text, "name": format_item_name(text)}


def _normalize_repeat_snapshot(raw: Any, issues: list[Issue], field: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    equipped_raw = _ensure_dict(raw.get("equipped_snapshot"), f"{field}.equipped_snapshot", issues)
    equipped: list[dict[str, Any]] = []
    for slot, key in sorted(equipped_raw.items()):
        if key is None or key == "":
            continue
        slot_key = str(slot)
        equipped.append({
            "slot": slot_key,
            "slot_name": format_key(slot_key),
            "key": str(key),
            "name": format_item_name(str(key)),
        })
    activity_key = str(raw.get("activity_key") or "")
    display = raw.get("skill_display_name") or (format_key(activity_key) if activity_key else None)
    potion = _optional_loadout_item(raw.get("potion_key"), f"{field}.potion_key", issues)
    spell = _optional_loadout_item(raw.get("spell_name"), f"{field}.spell_name", issues)
    arrows = _optional_loadout_item(raw.get("arrows_key"), f"{field}.arrows_key", issues)
    runes = _optional_loadout_item(raw.get("runes_key"), f"{field}.runes_key", issues)
    weapon_slot = raw.get("weapon_slot")
    weapon_slot_name = format_key(str(weapon_slot)) if weapon_slot else None
    repeat_count = _safe_int(raw.get("repeat_count"), f"{field}.repeat_count", issues)
    has_data = bool(display or potion or spell or arrows or runes or equipped or weapon_slot or repeat_count)
    if not has_data:
        return None
    return {
        "activity_key": activity_key or None,
        "activity_name": display,
        "potion": potion,
        "spell": spell,
        "arrows": arrows,
        "runes": runes,
        "weapon_slot": str(weapon_slot) if weapon_slot else None,
        "weapon_slot_name": weapon_slot_name,
        "equipped": equipped,
        "repeat_count": repeat_count,
        "has_data": True,
    }


def _normalize_combat_loadout(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    food_raw = _ensure_dict(flags.get("equipped_food"), "flags.equipped_food", issues)
    food: list[dict[str, Any]] = []
    for key, qty in sorted(food_raw.items()):
        count = _safe_int(qty, f"flags.equipped_food.{key}", issues)
        if count <= 0:
            continue
        food.append({
            "key": str(key),
            "name": format_item_name(str(key)),
            "qty": count,
        })

    boss_kills_raw = _ensure_dict(
        flags.get("boss_coin_kills_by_boss"), "flags.boss_coin_kills_by_boss", issues,
    )
    boss_kills = [
        {
            "key": str(key),
            "name": format_key(str(key)),
            "kills": _safe_int(value, f"flags.boss_coin_kills_by_boss.{key}", issues),
        }
        for key, value in sorted(boss_kills_raw.items(), key=lambda item: item[0])
    ]
    boss_coin_day = _safe_int(flags.get("boss_coin_day"), "flags.boss_coin_day", issues)

    arrows_key = flags.get("equipped_arrows")
    runes_key = flags.get("equipped_runes")
    magic_spell = flags.get("magic_loadout_spell_name") or flags.get("active_spell")
    ranged_arrow = flags.get("ranged_loadout_arrow_key")

    boss_repeat = _normalize_repeat_progress(
        flags.get("active_boss_repeat_index"),
        flags.get("active_boss_repeat_total"),
        "active_boss_repeat",
        issues,
    )
    boss_repeat["snapshot"] = _normalize_repeat_snapshot(
        flags.get("active_boss_repeat_snapshot"), issues, "flags.active_boss_repeat_snapshot",
    )
    dungeon_repeat = _normalize_repeat_progress(
        flags.get("active_dungeon_repeat_index"),
        flags.get("active_dungeon_repeat_total"),
        "active_dungeon_repeat",
        issues,
    )
    dungeon_repeat["snapshot"] = _normalize_repeat_snapshot(
        flags.get("active_dungeon_repeat_snapshot"), issues, "flags.active_dungeon_repeat_snapshot",
    )

    food_eat_order = str(flags.get("food_eat_order") or "descending").strip().lower()
    if food_eat_order not in ("ascending", "descending"):
        food_eat_order = "descending"

    return {
        "food": food,
        "food_count": len(food),
        "food_eat_threshold_pct": _safe_int(
            flags.get("food_eat_threshold_pct"), "flags.food_eat_threshold_pct", issues, default=50,
        ),
        "food_eat_order": food_eat_order,
        "arrows": _optional_loadout_item(arrows_key, "flags.equipped_arrows", issues),
        "runes": _optional_loadout_item(runes_key, "flags.equipped_runes", issues),
        "magic_spell": _optional_loadout_item(magic_spell, "flags.magic_loadout_spell_name", issues),
        "ranged_arrow": _optional_loadout_item(ranged_arrow, "flags.ranged_loadout_arrow_key", issues),
        "boss_coin_day": boss_coin_day,
        "boss_coin_day_label": _format_boss_coin_day(boss_coin_day),
        "boss_coin_kills": boss_kills,
        "boss_repeat": boss_repeat,
        "dungeon_repeat": dungeon_repeat,
        "has_data": bool(
            food or boss_kills or boss_coin_day > 0
            or arrows_key or runes_key or magic_spell or ranged_arrow
            or boss_repeat["active"] or dungeon_repeat["active"]
            or boss_repeat.get("snapshot") or dungeon_repeat.get("snapshot")
        ),
    }


def _normalize_session_queue(raw: Any, issues: list[Issue]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for idx, entry in enumerate(_ensure_list(raw, "flags.session_queue", issues)):
        if not isinstance(entry, dict):
            issues.append(issue(
                "warning", "invalid_session_queue_entry",
                f"Session queue entry #{idx + 1} is not an object and was skipped.",
                field="flags.session_queue",
                params={"index": idx + 1},
            ))
            continue
        skill_name = str(entry.get("skill_name") or "")
        result.append({
            "skill_name": skill_name or None,
            "skill_display_name": entry.get("skill_display_name") or (format_key(skill_name) if skill_name else None),
            "activity_key": entry.get("activity_key"),
            "qty": _safe_int(entry.get("qty"), f"flags.session_queue[{idx}].qty", issues),
            "output_qty": _safe_int(entry.get("output_qty"), f"flags.session_queue[{idx}].output_qty", issues),
            "estimated_xp_gain": _safe_int(
                entry.get("estimated_xp_gain"), f"flags.session_queue[{idx}].estimated_xp_gain", issues,
            ),
            "estimated_duration_ms": _safe_int(
                entry.get("estimated_duration_ms"), f"flags.session_queue[{idx}].estimated_duration_ms", issues,
            ),
            "level_at_queue": _safe_int(entry.get("level_at_queue"), f"flags.session_queue[{idx}].level_at_queue", issues),
            "coin_refund": _safe_int(entry.get("coin_refund"), f"flags.session_queue[{idx}].coin_refund", issues),
            "catalyst_key": entry.get("catalyst_key"),
        })
    return result


def _normalize_hired_mercenaries(raw: Any, issues: list[Issue]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for idx, entry in enumerate(_ensure_list(raw, "flags.hired_mercenaries", issues)):
        if not isinstance(entry, dict):
            continue
        merc_id = str(entry.get("merc_id") or "")
        if not merc_id:
            continue
        meta = endgame_data.mercenary(merc_id)
        result.append({
            "id": merc_id,
            "name": meta.get("name") or format_key(merc_id),
            "emoji": meta.get("emoji") or "",
            "tier": meta.get("tier"),
            "combat_style": meta.get("combat_style"),
            "expires_at": _safe_int(entry.get("expires_at"), f"flags.hired_mercenaries[{idx}].expires_at", issues),
        })
    return result


def _normalize_heirlooms(
    flags: dict[str, Any],
    inventory: dict[str, Any],
    equipped_values: set[Any],
    issues: list[Issue],
) -> dict[str, Any]:
    xp_map = _ensure_dict(flags.get("heirloom_xp"), "flags.heirloom_xp", issues)
    mirror_raw = _ensure_dict(flags.get("heirloom_mirror_targets"), "flags.heirloom_mirror_targets", issues)
    item_keys = sorted(set(inventory.keys()) | set(xp_map.keys()) | {k for k in equipped_values if k})
    items: list[dict[str, Any]] = []
    for key in item_keys:
        item_key = str(key)
        if not is_heirloom_item(item_key) and item_key not in xp_map:
            continue
        skill = heirloom_skill(item_key)
        items.append({
            "key": item_key,
            "name": format_item_name(item_key),
            "skill": skill,
            "skill_name": format_key(skill) if skill else None,
            "xp": _safe_int(xp_map.get(item_key), f"flags.heirloom_xp.{item_key}", issues),
            "owned": _safe_int(inventory.get(item_key), f"inventory.{item_key}", issues, default=0) > 0,
            "equipped": item_key in equipped_values,
        })
    mirror_sessions = []
    for session_id, targets in mirror_raw.items():
        if not isinstance(targets, dict):
            continue
        mirror_sessions.append({
            "session_id": str(session_id),
            "targets": [
                {
                    "skill": str(skill),
                    "skill_name": format_key(str(skill)),
                    "item_key": str(item_key),
                    "item_name": format_item_name(str(item_key)),
                }
                for skill, item_key in sorted(targets.items(), key=lambda item: str(item[0]))
            ],
        })
    return {
        "items": items,
        "mirror_sessions": mirror_sessions,
        "has_data": bool(items or mirror_sessions),
    }


def _normalize_bulk_sell_receipts(raw: Any, issues: list[Issue]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for idx, entry in enumerate(_ensure_list(raw, "flags.bulk_sell_receipts", issues)):
        if not isinstance(entry, dict):
            continue
        items_raw = _ensure_dict(entry.get("items"), f"flags.bulk_sell_receipts[{idx}].items", issues)
        items = [
            {
                "key": str(key),
                "name": format_item_name(str(key)),
                "qty": _safe_int(qty, f"flags.bulk_sell_receipts[{idx}].items.{key}", issues),
            }
            for key, qty in sorted(items_raw.items())
        ]
        result.append({
            "at_ms": _safe_int(entry.get("at_ms"), f"flags.bulk_sell_receipts[{idx}].at_ms", issues),
            "coins": _safe_int(entry.get("coins"), f"flags.bulk_sell_receipts[{idx}].coins", issues),
            "items": items,
            "item_count": sum(item["qty"] for item in items),
        })
    result.sort(key=lambda row: row["at_ms"], reverse=True)
    return result


def _normalize_farming_meta(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    last_crop_raw = _ensure_dict(flags.get("last_crop_by_patch"), "flags.last_crop_by_patch", issues)
    last_crops: list[dict[str, Any]] = []
    for patch_key, crop_key in sorted(last_crop_raw.items(), key=lambda item: str(item[0])):
        patch_num = _safe_int(patch_key, f"flags.last_crop_by_patch.{patch_key}", issues, default=0)
        crop_str = str(crop_key)
        last_crops.append({
            "patch": patch_num,
            "crop_key": crop_str,
            "crop_name": format_item_name(crop_str),
        })
    fert_key = flags.get("last_fertilizer_key")
    fert_name = format_item_name(str(fert_key)) if fert_key else None
    magic_bean = bool(flags.get("magic_bean_planted"))
    hoed_plots = _safe_int(flags.get("hoed_plots"), "flags.hoed_plots", issues)
    hoeing_ends_at = _safe_int(flags.get("plot_hoeing_ends_at"), "flags.plot_hoeing_ends_at", issues)
    hoeing_started_at = _safe_int(flags.get("plot_hoeing_started_at"), "flags.plot_hoeing_started_at", issues)
    return {
        "hoed_plots": hoed_plots,
        "plot_hoeing_started_at": hoeing_started_at,
        "plot_hoeing_ends_at": hoeing_ends_at,
        "magic_bean_planted": magic_bean,
        "last_fertilizer_key": str(fert_key) if fert_key else None,
        "last_fertilizer_name": fert_name,
        "last_crops_by_patch": last_crops,
        "has_data": magic_bean or bool(fert_key) or bool(last_crops) or hoed_plots > 0 or hoeing_ends_at > 0,
    }


def _normalize_prayer_pity(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    divine = _safe_int(flags.get("divine_pity_misses"), "flags.divine_pity_misses", issues)
    dwarven = _safe_int(flags.get("dwarven_pity_claims"), "flags.dwarven_pity_claims", issues)
    return {
        "divine_pity_misses": divine,
        "dwarven_pity_claims": dwarven,
        "has_data": divine > 0 or dwarven > 0,
    }


def _normalize_guild_meta(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    tiers_raw = _ensure_dict(flags.get("guild_daily_tier_counts"), "flags.guild_daily_tier_counts", issues)
    tier_counts = [
        {
            "key": str(key),
            "name": format_key(str(key)),
            "count": _safe_int(qty, f"flags.guild_daily_tier_counts.{key}", issues),
        }
        for key, qty in sorted(tiers_raw.items())
    ]
    reset_raw = _ensure_dict(flags.get("guild_quest_reset_levels"), "flags.guild_quest_reset_levels", issues)
    reset_levels = [
        {
            "skill": str(skill),
            "skill_name": format_key(str(skill)),
            "level": _safe_int(level, f"flags.guild_quest_reset_levels.{skill}", issues),
        }
        for skill, level in sorted(reset_raw.items())
    ]
    return {
        "daily_tier_counts": tier_counts,
        "quest_reset_levels": reset_levels,
        "has_data": bool(tier_counts or reset_levels),
    }


ELDER_SKILL_ORDER: tuple[str, ...] = (
    "mining", "fishing", "woodcutting",
    "smithing", "cooking",
    "agility",
    "attack", "strength", "defense", "ranged", "magic", "hitpoints",
)


def _normalize_elder_isle(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    levels_raw = _ensure_dict(flags.get("elder_skill_levels"), "flags.elder_skill_levels", issues)
    xp_raw = _ensure_dict(flags.get("elder_skill_xp"), "flags.elder_skill_xp", issues)
    explicit_keys = set(levels_raw.keys()) | set(xp_raw.keys())
    skill_keys = sorted(
        explicit_keys,
        key=lambda key: (
            ELDER_SKILL_ORDER.index(key) if key in ELDER_SKILL_ORDER else len(ELDER_SKILL_ORDER),
            str(key),
        ),
    )
    skills: list[dict[str, Any]] = []
    for skill_key in skill_keys:
        level = _safe_int(
            levels_raw.get(skill_key),
            f"flags.elder_skill_levels.{skill_key}",
            issues,
            default=1,
        )
        xp = _safe_int(xp_raw.get(skill_key), f"flags.elder_skill_xp.{skill_key}", issues)
        skills.append({
            "key": skill_key,
            "name": format_key(skill_key),
            "level": level,
            "xp": xp,
        })
    craft_queue_raw = _ensure_list(flags.get("elder_craft_queue"), "flags.elder_craft_queue", issues)
    craft_queue = [
        {"key": str(piece), "name": format_item_name(str(piece))}
        for piece in craft_queue_raw
    ]
    sigils_raw = _ensure_dict(flags.get("embedded_sigils"), "flags.embedded_sigils", issues)
    embedded_sigils = [
        {
            "piece_key": str(piece),
            "piece_name": format_item_name(str(piece)),
            "sigil_key": str(sigil),
            "sigil_name": format_item_name(str(sigil)),
        }
        for piece, sigil in sorted(sigils_raw.items(), key=lambda item: str(item[0]))
    ]
    quests_raw = flags.get("elder_quests_completed")
    if quests_raw is None:
        quest_keys: list[str] = []
    elif isinstance(quests_raw, list):
        quest_keys = [str(q) for q in quests_raw]
    elif isinstance(quests_raw, set):
        quest_keys = [str(q) for q in quests_raw]
    else:
        issues.append(issue(
            "warning", "invalid_elder_quests",
            "Field flags.elder_quests_completed is not a list or set.",
            field="flags.elder_quests_completed",
        ))
        quest_keys = []
    quests_completed = [
        {"key": qid, "name": format_key(qid)}
        for qid in sorted(quest_keys)
    ]
    unlocked = bool(flags.get("elder_isle_unlocked"))
    on_isle = bool(flags.get("on_elder_isle"))
    welcomed = bool(flags.get("elder_isle_welcomed"))
    sea_serpent = bool(flags.get("sea_serpent_defeated"))
    total_level = sum(skill["level"] for skill in skills) if skills else 0
    return {
        "unlocked": unlocked,
        "on_elder_isle": on_isle,
        "welcomed": welcomed,
        "sea_serpent_defeated": sea_serpent,
        "skills": skills,
        "total_level": total_level,
        "craft_queue": craft_queue,
        "embedded_sigils": embedded_sigils,
        "quests_completed": quests_completed,
        "has_data": (
            unlocked or on_isle or sea_serpent or welcomed
            or bool(skills) or bool(craft_queue) or bool(embedded_sigils) or bool(quests_completed)
        ),
    }


def _normalize_quest_resets(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    daily_hour = _safe_int(
        flags.get("daily_reset_hour"), "flags.daily_reset_hour", issues, default=6,
    )
    daily_next = _safe_int(
        flags.get("daily_quest_next_reset_at"), "flags.daily_quest_next_reset_at", issues,
    )
    weekly_next = _safe_int(
        flags.get("weekly_quest_next_reset_at"), "flags.weekly_quest_next_reset_at", issues,
    )
    guild_next = _safe_int(
        flags.get("guild_daily_next_reset_at"), "flags.guild_daily_next_reset_at", issues,
    )
    generated = {
        key: _safe_int(flags.get(key), f"flags.{key}", issues)
        for key in ("daily_quest_generated_at", "weekly_quest_generated_at", "guild_daily_generated_at")
    }
    return {
        "daily_generated_at": generated["daily_quest_generated_at"],
        "weekly_generated_at": generated["weekly_quest_generated_at"],
        "guild_daily_generated_at": generated["guild_daily_generated_at"],
        "daily_reset_hour": daily_hour,
        "daily_next_reset_at": daily_next,
        "weekly_next_reset_at": weekly_next,
        "guild_daily_next_reset_at": guild_next,
        "has_data": (
            daily_next > 0 or weekly_next > 0 or guild_next > 0 or daily_hour != 6
        ),
    }


def _normalize_game_backup(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    folder_uri = str(flags.get("backup_folder_uri") or "").strip()
    frequency = str(flags.get("backup_frequency") or "").strip()
    last_at = _safe_int(flags.get("last_backup_at"), "flags.last_backup_at", issues)
    last_ok = bool(flags.get("last_backup_ok", True))
    last_error = str(flags.get("last_backup_error") or "").strip()
    enabled = bool(folder_uri)
    return {
        "enabled": enabled,
        "frequency": frequency or None,
        "count": _safe_int(flags.get("backup_count"), "flags.backup_count", issues, default=1),
        "last_at": last_at,
        "last_ok": last_ok,
        "last_error": last_error if not last_ok and last_error else None,
        "has_data": enabled or last_at > 0 or bool(frequency),
    }


CARNIVAL_TAB_KEYS: tuple[str, ...] = ("idle", "active", "prize_shop")


def _normalize_carnival(
    flags: dict[str, Any],
    cooldowns: dict[str, Any],
    issues: list[Issue],
) -> dict[str, Any]:
    diff_raw = _ensure_dict(flags.get("carnival_difficulties"), "flags.carnival_difficulties", issues)
    difficulty_settings = [
        {
            "key": str(game_key),
            "name": format_key(str(game_key)),
            "difficulty": str(level),
            "difficulty_label": format_key(str(level)),
        }
        for game_key, level in sorted(diff_raw.items(), key=lambda item: str(item[0]))
    ]
    tab = _safe_int(flags.get("carnival_tab"), "flags.carnival_tab", issues)
    tab_key = CARNIVAL_TAB_KEYS[tab] if 0 <= tab < len(CARNIVAL_TAB_KEYS) else str(tab)
    return {
        "tab": tab,
        "tab_key": tab_key,
        "difficulty_settings": difficulty_settings,
        "cooldowns": cooldowns,
        "has_data": bool(difficulty_settings) or tab > 0 or any(cooldowns.values()),
    }


def _normalize_ui_preferences(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    theme_raw = str(flags.get("theme_preference") or "dark").strip().lower()
    if theme_raw not in {"dark", "light", "system"}:
        issues.append(issue(
            "info", "unknown_theme",
            f'Unknown theme "{theme_raw}" – showing as custom.',
            field="flags.theme_preference",
        ))
    theme = theme_raw if theme_raw in {"dark", "light", "system"} else theme_raw
    font_scale_raw = flags.get("font_scale")
    font_scale = 1.0
    if font_scale_raw is not None:
        try:
            font_scale = float(font_scale_raw)
        except (TypeError, ValueError):
            issues.append(issue(
                "warning", "invalid_font_scale",
                "Field flags.font_scale is not a number.",
                field="flags.font_scale",
            ))
    compact = bool(flags.get("compact_numbers"))
    return {
        "theme": theme,
        "compact_numbers": compact,
        "font_scale": font_scale,
        "has_data": theme not in {"dark", ""} or compact or abs(font_scale - 1.0) > 0.01,
    }


def _normalize_dungeon_last_runs(raw: Any, issues: list[Issue]) -> list[dict[str, Any]]:
    stats_raw = _ensure_dict(raw, "flags.dungeon_last_run_stats", issues)
    result = []
    for key, stats in stats_raw.items():
        if not isinstance(stats, dict):
            continue
        result.append({
            "key": str(key),
            "name": format_key(str(key)),
            "food_consumed": _safe_int(stats.get("food_consumed"), f"dungeon_last_run.{key}.food", issues),
            "kill_count": _safe_int(stats.get("kill_count"), f"dungeon_last_run.{key}.kills", issues),
            "survived": bool(stats.get("survived", True)),
        })
    result.sort(key=lambda row: row["kill_count"], reverse=True)
    return result


HOUSE_GRID_SIZE = 18


def _normalize_house_layout(
    raw: Any,
    issues: list[Issue],
    field_prefix: str,
) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        issues.append(issue(
            "warning", "invalid_house_layout",
            f'Field "{field_prefix}" is not an object – house layout ignored.',
            field=field_prefix,
        ))
        return None

    rooms_raw = _ensure_list(raw.get("rooms"), f"{field_prefix}.rooms", issues)
    rooms: list[dict[str, Any]] = []
    for idx, room in enumerate(rooms_raw):
        if not isinstance(room, dict):
            issues.append(issue(
                "warning", "invalid_house_room",
                f"House room #{idx + 1} was skipped.",
                field=f"{field_prefix}.rooms[{idx}]",
            ))
            continue
        w = _safe_int(room.get("w"), f"{field_prefix}.rooms[{idx}].w", issues, default=1)
        h = _safe_int(room.get("h"), f"{field_prefix}.rooms[{idx}].h", issues, default=1)
        floor = str(room.get("floor") or "dark")
        rooms.append({
            "index": idx + 1,
            "x": _safe_int(room.get("x"), f"{field_prefix}.rooms[{idx}].x", issues),
            "y": _safe_int(room.get("y"), f"{field_prefix}.rooms[{idx}].y", issues),
            "w": max(w, 1),
            "h": max(h, 1),
            "floor": floor,
            "floor_name": format_key(floor),
            "cells": max(w, 1) * max(h, 1),
        })

    coord_scale = _safe_int(raw.get("coord_scale"), f"{field_prefix}.coord_scale", issues, default=1)
    if coord_scale < 1:
        coord_scale = 1

    placements_raw = _ensure_list(raw.get("placements"), f"{field_prefix}.placements", issues)
    placements: list[dict[str, Any]] = []
    for idx, placement in enumerate(placements_raw):
        if not isinstance(placement, dict):
            issues.append(issue(
                "warning", "invalid_house_placement",
                f"House placement #{idx + 1} was skipped.",
                field=f"{field_prefix}.placements[{idx}]",
            ))
            continue
        item_key = str(placement.get("item") or "")
        meta = house_item_meta(item_key)
        px = _safe_int(placement.get("x"), f"{field_prefix}.placements[{idx}].x", issues)
        py = _safe_int(placement.get("y"), f"{field_prefix}.placements[{idx}].y", issues)
        placements.append({
            "item": item_key,
            "name": house_item_name(item_key),
            "x": px,
            "y": py,
            "cell_x": px // coord_scale,
            "cell_y": py // coord_scale,
            "category": meta["category"],
            "footprint_w": meta["footprint_w"],
            "footprint_h": meta["footprint_h"],
            "wall_mounted": meta["wall_mounted"],
            "anchor": meta["anchor"],
            "level_required": meta["level_required"],
        })

    storage_raw = _ensure_dict(raw.get("storage"), f"{field_prefix}.storage", issues)
    storage: list[dict[str, Any]] = []
    for key, qty in sorted(storage_raw.items()):
        count = _safe_int(qty, f"{field_prefix}.storage.{key}", issues)
        if count <= 0:
            continue
        storage.append({
            "key": str(key),
            "name": house_item_name(str(key)),
            "qty": count,
        })

    ground = str(raw.get("ground") or "ground_1")
    room_cells = sum(room["cells"] for room in rooms)

    return {
        "rooms": rooms,
        "placements": placements,
        "storage": storage,
        "ground": ground,
        "ground_name": house_ground_name(ground),
        "coord_scale": coord_scale,
        "grid_size": HOUSE_GRID_SIZE,
        "stats": {
            "room_count": len(rooms),
            "room_cells": room_cells,
            "placement_count": len(placements),
            "storage_items": sum(entry["qty"] for entry in storage),
            "storage_kinds": len(storage),
            "max_rooms": house_max_rooms(),
        },
    }


def _normalize_house_bundle(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    layout = _normalize_house_layout(flags.get("house"), issues, "flags.house")

    draft: dict[str, Any] | None = None
    draft_raw = flags.get("house_draft")
    if isinstance(draft_raw, dict):
        draft_layout = _normalize_house_layout(
            draft_raw.get("layout"), issues, "flags.house_draft.layout",
        )
        built_room_index = _ensure_list(
            draft_raw.get("built_room_index"), "flags.house_draft.built_room_index", issues,
        )
        if draft_layout is not None:
            draft = {
                "layout": draft_layout,
                "built_room_index": built_room_index,
            }

    blueprints: list[dict[str, Any]] = []
    for idx, blueprint in enumerate(_ensure_list(flags.get("house_blueprints"), "flags.house_blueprints", issues)):
        if not isinstance(blueprint, dict):
            issues.append(issue(
                "warning", "invalid_house_blueprint",
                f"House blueprint #{idx + 1} was skipped.",
                field=f"flags.house_blueprints[{idx}]",
            ))
            continue
        blueprint_layout = _normalize_house_layout(
            blueprint.get("layout"), issues, f"flags.house_blueprints[{idx}].layout",
        )
        if blueprint_layout is None:
            continue
        blueprints.append({
            "slot": _safe_int(blueprint.get("slot"), f"flags.house_blueprints[{idx}].slot", issues, default=idx),
            "name": str(blueprint.get("name") or f"Blueprint {idx + 1}"),
            "layout": blueprint_layout,
        })
    blueprints.sort(key=lambda row: row["slot"])

    return {
        "layout": layout,
        "draft": draft,
        "blueprints": blueprints,
    }


def _normalize_seasonal(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    banners_raw = flags.get("seasonal_banners_earned")
    banners = []
    if isinstance(banners_raw, list):
        for entry in banners_raw:
            if not isinstance(entry, dict):
                continue
            banners.append({
                "event_id": entry.get("event_id"),
                "name": entry.get("event_display_name") or format_key(str(entry.get("event_id") or "")),
                "display_text": entry.get("display_text"),
                "completed_at": entry.get("completed_at_ms"),
            })
    elif banners_raw is not None:
        issues.append(issue("warning", "invalid_type", 'Field "seasonal_banners_earned" is not a list.', field="flags.seasonal_banners_earned"))

    progress = _ensure_dict(flags.get("seasonal_bounty_progress"), "flags.seasonal_bounty_progress", issues)
    slots = _ensure_list(flags.get("seasonal_bounty_slots"), "flags.seasonal_bounty_slots", issues)
    bounties = []
    for slot_id in slots:
        key = str(slot_id)
        bounties.append({
            "id": key,
            "name": format_key(key),
            "progress": _safe_int(progress.get(key, progress.get(slot_id)), f"seasonal_bounty.{key}", issues),
        })

    tokens = _ensure_dict(flags.get("seasonal_tokens_by_event"), "flags.seasonal_tokens_by_event", issues)
    market = _ensure_dict(flags.get("seasonal_market_purchases"), "flags.seasonal_market_purchases", issues)
    reward_tiers = _ensure_dict(
        flags.get("seasonal_reward_tiers_claimed"), "flags.seasonal_reward_tiers_claimed", issues,
    )
    reward_tiers_claimed: dict[str, list[int]] = {}
    for event_id, tiers in reward_tiers.items():
        if not isinstance(tiers, list):
            continue
        reward_tiers_claimed[str(event_id)] = sorted(
            _safe_int(tier, f"flags.seasonal_reward_tiers_claimed.{event_id}", issues)
            for tier in tiers
        )
    boss_token_day = _safe_int(flags.get("seasonal_boss_token_day"), "flags.seasonal_boss_token_day", issues)
    return {
        "event_id": flags.get("seasonal_bounty_event_id"),
        "tokens": {str(k): _safe_int(v, f"seasonal_tokens.{k}", issues) for k, v in tokens.items()},
        "bounties": bounties,
        "banners": banners,
        "boss_tokens_today": _safe_int(
            flags.get("seasonal_boss_tokens_today"), "flags.seasonal_boss_tokens_today", issues,
        ),
        "boss_token_day": boss_token_day,
        "boss_token_day_label": _format_boss_coin_day(boss_token_day),
        "market_purchases": [
            {
                "key": str(key),
                "name": format_key(str(key)),
                "qty": _safe_int(qty, f"flags.seasonal_market_purchases.{key}", issues),
            }
            for key, qty in sorted(market.items())
        ],
        "reward_tiers_claimed": reward_tiers_claimed,
    }


def _as_str_list(value: Any, field: str, issues: list[Issue]) -> list[str]:
    """Kotlin Set/List fields arrive as JSON arrays; tolerate missing values."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    issues.append(issue(
        "warning", "coerced_empty_list",
        f'Field "{field}" is not a list – skipped.',
        field=field,
        params={"field": field},
    ))
    return []


def _enchant_quality_key(quality: float) -> str:
    if quality >= 0.95:
        return "perfect"
    if quality >= 0.70:
        return "strong"
    if quality >= 0.35:
        return "steady"
    return "faint"


def _normalize_enchant_line(raw: Any, field: str, issues: list[Issue]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        quality = float(raw.get("quality") or 0)
    except (TypeError, ValueError):
        quality = 0.0
    effect = str(raw.get("effect") or "")
    tier = str(raw.get("tier") or "")
    return {
        "effect": effect,
        "effect_labels": endgame_data.enchant_effect_labels().get(effect, {}),
        "tier": tier,
        "tier_labels": endgame_data.enchant_tier_labels().get(tier, {}),
        "value": _safe_int(raw.get("value"), f"{field}.value", issues),
        "quality": round(quality, 3),
        "quality_key": _enchant_quality_key(quality),
        "quality_labels": (endgame_data.endgame_data().get("enchant_qualities") or {}).get(
            _enchant_quality_key(quality), {},
        ),
    }


def _normalize_enchanting(
    flags: dict[str, Any], equipped_values: set[str], issues: list[Issue],
) -> dict[str, Any]:
    items = []
    raw = _ensure_dict(flags.get("enchantments"), "flags.enchantments", issues)
    for item_key, lines_raw in sorted(raw.items(), key=lambda kv: str(kv[0])):
        lines = [
            line for line in (
                _normalize_enchant_line(entry, f"flags.enchantments.{item_key}[{idx}]", issues)
                for idx, entry in enumerate(
                    _ensure_list(lines_raw, f"flags.enchantments.{item_key}", issues)
                )
            ) if line
        ]
        if not lines:
            continue
        items.append({
            "key": str(item_key),
            "name": format_item_name(str(item_key)),
            "equipped": str(item_key) in equipped_values,
            "lines": lines,
        })
    pending = None
    pending_raw = flags.get("pending_enchant")
    if isinstance(pending_raw, dict):
        line = _normalize_enchant_line(pending_raw.get("line"), "flags.pending_enchant.line", issues)
        item_key = str(pending_raw.get("item") or "")
        if line and item_key:
            pending = {
                "key": item_key,
                "name": format_item_name(item_key),
                "slot": _safe_int(pending_raw.get("slot"), "flags.pending_enchant.slot", issues),
                "line": line,
            }
    return {
        "items": items,
        "pending": pending,
        "line_count": sum(len(i["lines"]) for i in items),
        "has_data": bool(items or pending),
    }


def _normalize_gear_presets(raw: Any, issues: list[Issue]) -> list[dict[str, Any]]:
    presets = []
    for idx, entry in enumerate(_ensure_list(raw, "flags.gear_presets", issues)):
        if not isinstance(entry, dict):
            continue
        equipped = _ensure_dict(entry.get("equipped"), f"flags.gear_presets[{idx}].equipped", issues)
        spell = entry.get("spell")
        arrow = entry.get("arrow")
        presets.append({
            "name": str(entry.get("name") or f"#{idx + 1}"),
            "weapon_slot": entry.get("weapon_slot"),
            "arrow": arrow,
            "arrow_name": format_item_name(str(arrow)) if arrow else None,
            "spell": spell,
            "spell_name": format_key(str(spell)) if spell else None,
            "items": [
                {
                    "slot": str(slot),
                    "slot_name": format_key(str(slot)),
                    "key": item_key,
                    "name": format_item_name(str(item_key)) if item_key else None,
                }
                for slot, item_key in equipped.items()
            ],
        })
    return presets


def _normalize_achievements(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    earned_raw = _ensure_dict(flags.get("hidden_achievements"), "flags.hidden_achievements", issues)
    earned = {
        str(k): _safe_int(v, f"flags.hidden_achievements.{k}", issues)
        for k, v in earned_raw.items()
    }
    catalog = endgame_data.achievements()
    known_ids = {a["id"] for a in catalog}
    entries = []
    for ach in catalog:
        ach_id = ach["id"]
        entries.append({
            "id": ach_id,
            "group": ach.get("group") or "",
            "emoji": ach.get("emoji") or "",
            "hidden": bool(ach.get("hidden")),
            "names": ach.get("name") or {},
            "descs": ach.get("desc") or {},
            "earned": ach_id in earned,
            "earned_at": earned.get(ach_id) or 0,
        })
    for ach_id in sorted(set(earned) - known_ids):
        entries.append({
            "id": ach_id,
            "group": "",
            "emoji": "🏆",
            "hidden": False,
            "names": {"en": format_key(ach_id)},
            "descs": {},
            "earned": True,
            "earned_at": earned[ach_id],
        })
    regular = [e for e in entries if not e["hidden"]]
    hidden = [e for e in entries if e["hidden"]]
    stats_raw = _ensure_dict(flags.get("lifetime_stats"), "flags.lifetime_stats", issues)
    lifetime_stats = [
        {
            "key": str(k),
            "name": format_key(str(k)),
            "value": _safe_int(v, f"flags.lifetime_stats.{k}", issues),
        }
        for k, v in sorted(stats_raw.items(), key=lambda kv: str(kv[0]))
    ]
    return {
        "entries": entries,
        "earned_count": sum(1 for e in regular if e["earned"]),
        "total_count": len(regular),
        "hidden_earned_count": sum(1 for e in hidden if e["earned"]),
        "hidden_total_count": len(hidden),
        "lifetime_stats": lifetime_stats,
        "has_data": bool(earned or lifetime_stats),
    }


def _normalize_raids(
    flags: dict[str, Any],
    enemy_kills: dict[str, Any],
    mercenaries: list[dict[str, Any]],
    issues: list[Issue],
) -> dict[str, Any]:
    bosses = []
    for key, meta in sorted(
        endgame_data.raid_bosses().items(),
        key=lambda kv: (kv[1].get("combat_level_required") or 0, kv[0]),
    ):
        bosses.append({
            "key": key,
            "name": meta.get("name") or format_key(key),
            "emoji": meta.get("emoji") or "",
            "combat_level_required": meta.get("combat_level_required"),
            "kills": _safe_int(enemy_kills.get(key), f"flags.enemy_kills.{key}", issues),
        })
    return {
        "bosses": bosses,
        "mercenaries": mercenaries,
        "total_kills": sum(b["kills"] for b in bosses),
        "has_data": bool(mercenaries) or any(b["kills"] for b in bosses),
    }


def _normalize_siege(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    def faction_info(faction_id: str) -> dict[str, Any]:
        meta = endgame_data.siege_faction(faction_id)
        return {
            "faction": faction_id,
            "faction_names": meta.get("name") or {"en": format_key(faction_id)},
            "faction_emoji": meta.get("emoji") or "",
        }

    warband = None
    wb = flags.get("siege_warband")
    if isinstance(wb, dict) and wb.get("faction"):
        warband = {
            **faction_info(str(wb.get("faction"))),
            "threat": _safe_int(wb.get("threat"), "flags.siege_warband.threat", issues),
            "warlord": bool(wb.get("warlord")),
            "sighted_at": _safe_int(wb.get("sighted_at"), "flags.siege_warband.sighted_at", issues),
            "arrives_at": _safe_int(wb.get("arrives_at"), "flags.siege_warband.arrives_at", issues),
            "paused": wb.get("paused_at") is not None,
        }
    history = []
    for idx, rec in enumerate(_ensure_list(flags.get("siege_history"), "flags.siege_history", issues)):
        if not isinstance(rec, dict):
            continue
        history.append({
            **faction_info(str(rec.get("faction") or "")),
            "at": _safe_int(rec.get("at"), f"flags.siege_history[{idx}].at", issues),
            "threat": _safe_int(rec.get("threat"), f"flags.siege_history[{idx}].threat", issues),
            "held": bool(rec.get("held")),
            "kills": _safe_int(rec.get("kills"), f"flags.siege_history[{idx}].kills", issues),
            "warlord": bool(rec.get("warlord")),
        })
    history.sort(key=lambda r: r["at"], reverse=True)
    loadout_raw = _ensure_dict(flags.get("siege_loadout"), "flags.siege_loadout", issues)
    loadout = [
        {
            "slot": slot,
            "slot_name": format_key(slot),
            "value": loadout_raw.get(slot, "best"),
            "name": (
                None if loadout_raw.get(slot, "best") in (None, "best")
                else format_item_name(str(loadout_raw.get(slot)))
            ),
        }
        for slot in ("arrows", "runes", "logs", "food", "spikes", "repair")
    ]
    guard_pet = flags.get("siege_guard_pet")
    wins = _safe_int(flags.get("siege_wins"), "flags.siege_wins", issues)
    losses = _safe_int(flags.get("siege_losses"), "flags.siege_losses", issues)
    best = _safe_int(flags.get("siege_best_threat"), "flags.siege_best_threat", issues)
    return {
        "enabled": not bool(flags.get("sieges_off")),
        "threat": _safe_int(flags.get("siege_threat"), "flags.siege_threat", issues, default=1),
        "best_threat": best,
        "wins": wins,
        "losses": losses,
        "warlords_slain": _safe_int(flags.get("siege_warlords_slain"), "flags.siege_warlords_slain", issues),
        "steady_holds": _safe_int(flags.get("siege_steady_holds"), "flags.siege_steady_holds", issues),
        "guardian_earned": bool(flags.get("siege_guardian_earned")),
        "guard_pet": guard_pet,
        "guard_pet_name": (endgame_data.pet(str(guard_pet)).get("name") or format_key(str(guard_pet))) if guard_pet else None,
        "last_sighted_day": _safe_int(flags.get("siege_last_sighted_day"), "flags.siege_last_sighted_day", issues),
        "last_collected_at": _safe_int(flags.get("siege_last_collected_at"), "flags.siege_last_collected_at", issues),
        "warband": warband,
        "loadout": loadout,
        "history": history,
        "has_data": bool(warband or history or wins or losses or best),
    }


def _normalize_pets(pets_raw: list[Any]) -> list[dict[str, Any]]:
    result = []
    for entry in pets_raw:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        pet_id = str(entry["id"])
        meta = endgame_data.pet(pet_id)
        try:
            xp = int(entry.get("xp") or 0)
        except (TypeError, ValueError):
            xp = 0
        result.append({
            **entry,
            "id": pet_id,
            "name": meta.get("name") or format_key(pet_id),
            "emoji": meta.get("emoji") or "",
            "rarity": meta.get("rarity"),
            "boost_percent": entry.get("boost_percent") or 0,
            "xp": xp,
            "level": level_for_xp(xp),
            "ascension": entry.get("ascension") or 0,
        })
    return result


def _normalize_pet_arena(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    def pet_names(ids: list[str]) -> list[dict[str, str]]:
        return [
            {"id": pid, "name": endgame_data.pet(pid).get("name") or format_key(pid)}
            for pid in ids
        ]

    banked_raw = flags.get("pet_arena_banked")
    banked = None
    if isinstance(banked_raw, dict):
        banked = {
            "fights": _safe_int(banked_raw.get("fights"), "flags.pet_arena_banked.fights", issues),
            "wins": _safe_int(banked_raw.get("wins"), "flags.pet_arena_banked.wins", issues),
            "wiped": bool(banked_raw.get("wiped")),
        }
    starter = flags.get("pet_arena_starter")
    team = _as_str_list(flags.get("pet_team"), "flags.pet_team", issues)
    badges = _as_str_list(flags.get("pet_badges"), "flags.pet_badges", issues)
    wins = _safe_int(flags.get("pet_arena_wins"), "flags.pet_arena_wins", issues)
    run_key = flags.get("pet_arena_run_key")
    return {
        "starter": starter,
        "team": pet_names(team),
        "challenge_team": pet_names(
            _as_str_list(flags.get("pet_challenge_team"), "flags.pet_challenge_team", issues),
        ),
        "badges": [{"key": b, "name": format_key(b)} for b in sorted(badges)],
        "wins": wins,
        "ultimate_wins": _safe_int(flags.get("pet_ultimate_wins"), "flags.pet_ultimate_wins", issues),
        "run_key": run_key,
        "run_name": format_key(str(run_key)) if run_key else None,
        "run_left": _safe_int(flags.get("pet_arena_run_left"), "flags.pet_arena_run_left", issues),
        "banked": banked,
        "has_data": bool(starter or team or badges or wins or banked),
    }


def _normalize_story(flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    delivered = _as_str_list(flags.get("story_delivered"), "flags.story_delivered", issues)
    read = set(_as_str_list(flags.get("story_read"), "flags.story_read", issues))
    counters = {
        str(k): _safe_int(v, f"flags.story_counters.{k}", issues)
        for k, v in _ensure_dict(flags.get("story_counters"), "flags.story_counters", issues).items()
    }
    started = bool(flags.get("story_started"))
    chapter = _safe_int(flags.get("story_chapter"), "flags.story_chapter", issues)
    island = str(flags.get("island_name") or "").strip() or None
    return {
        "started": started,
        "chapter": chapter,
        "island_name": island,
        "delivered": [{"key": k, "name": format_key(k), "read": k in read} for k in delivered],
        "unread_count": sum(1 for k in delivered if k not in read),
        "counters": [{"key": k, "name": format_key(k), "value": v} for k, v in sorted(counters.items())],
        "has_data": started or chapter > 0 or bool(delivered) or bool(island),
    }


TEMPER_ROMAN = ("", "I", "II", "III", "IV", "V")


def _int_map(raw: Any, field: str, issues: list[Issue]) -> dict[str, int]:
    return {
        str(k): _safe_int(v, f"{field}.{k}", issues)
        for k, v in _ensure_dict(raw, field, issues).items()
    }


def _feature(raw: dict[str, Any], key: str, issues: list[Issue]) -> dict[str, Any]:
    features = raw.get("feature_state")
    if features is None or features == "":
        return {}
    if not isinstance(features, dict):
        issues.append(issue(
            "warning", "coerced_empty_dict",
            'Field "feature_state" is not an object – treated as empty.',
            field="feature_state",
            params={"field": "feature_state"},
        ))
        return {}
    return _ensure_dict(features.get(key), f"feature_state.{key}", issues)


def _normalize_trials(
    raw: dict[str, Any],
    enemy_kills: dict[str, Any],
    equipped_values: set[str],
    issues: list[Issue],
) -> dict[str, Any]:
    """Hard Mode (Trials) ladder, Tempering, boss gems and Awakened bosses (app v2.4+)."""
    hard = _feature(raw, "hard_mode", issues)
    meta = endgame_data.trials()
    clears = _int_map(hard.get("clears"), "feature_state.hard_mode.clears", issues)
    runs = _int_map(hard.get("runs"), "feature_state.hard_mode.runs", issues)
    best = _int_map(hard.get("best_kills"), "feature_state.hard_mode.best_kills", issues)
    marks = set(_as_str_list(hard.get("marks"), "feature_state.hard_mode.marks", issues))
    mark_clears = int(meta.get("mark_clears") or 30)

    ladder_meta = [r for r in meta.get("ladder") or [] if isinstance(r, dict) and r.get("key")]
    known_keys = [r["key"] for r in ladder_meta]
    extra_keys = sorted((set(clears) | set(runs) | set(best) | marks) - set(known_keys))
    ladder = []
    previous_marked = True
    for idx, key in enumerate(known_keys + extra_keys):
        info = ladder_meta[idx] if idx < len(ladder_meta) else {}
        marked = key in marks
        ladder.append({
            "key": key,
            "rung": info.get("rung") or idx + 1,
            "name": info.get("name") or format_key(key.removeprefix("hard_")),
            "clear_kills": info.get("clear_kills"),
            "recommended_level": info.get("recommended_level"),
            "clears": clears.get(key, 0),
            "runs": runs.get(key, 0),
            "best_kills": best.get(key, 0),
            "mark": marked,
            "unlocked": idx == 0 or previous_marked or key in clears or key in runs,
        })
        previous_marked = marked

    gems_meta = meta.get("gems") or {}
    tempers = _int_map(hard.get("tempers"), "feature_state.hard_mode.tempers", issues)
    sockets = {
        str(k): str(v)
        for k, v in _ensure_dict(hard.get("sockets"), "feature_state.hard_mode.sockets", issues).items()
        if v
    }
    pct = int(meta.get("temper_pct_per_tier") or 10)
    tempered = []
    for item_key in sorted(set(tempers) | set(sockets)):
        tier = tempers.get(item_key, 0)
        gem = sockets.get(item_key)
        gem_meta = gems_meta.get(gem) or {} if gem else {}
        tempered.append({
            "key": item_key,
            "name": format_item_name(item_key),
            "equipped": item_key in equipped_values,
            "tier": tier,
            "tier_label": TEMPER_ROMAN[tier] if 0 <= tier < len(TEMPER_ROMAN) else str(tier),
            "bonus_pct": tier * pct,
            "gem": gem,
            "gem_name": format_item_name(gem) if gem else None,
            "gem_stat": gem_meta.get("stat"),
            "gem_stat_name": format_key(str(gem_meta["stat"])) if gem_meta.get("stat") else None,
            "gem_amount": gem_meta.get("amount"),
        })

    crafted = set(_as_str_list(hard.get("awakened"), "feature_state.hard_mode.awakened", issues))
    awakened = []
    for boss in meta.get("awakened") or []:
        if not isinstance(boss, dict) or not boss.get("key"):
            continue
        item = str(boss.get("awakened_item") or "")
        awakened.append({
            "key": boss["key"],
            "name": boss.get("name") or format_key(boss["key"]),
            "emoji": boss.get("emoji") or "",
            "kills": _safe_int(enemy_kills.get(boss["key"]), f"flags.enemy_kills.{boss['key']}", issues),
            "item": item or None,
            "item_name": format_item_name(item) if item else None,
            "item_crafted": item in crafted,
        })
    for item in sorted(crafted - {a["item"] for a in awakened}):
        awakened.append({
            "key": item, "name": format_item_name(item), "emoji": "", "kills": 0,
            "item": item, "item_name": format_item_name(item), "item_crafted": True,
        })

    return {
        "title_labels": meta.get("title") or {},
        "mark_clears": mark_clears,
        "ladder": ladder,
        "marks_earned": len(marks),
        "total_clears": sum(clears.values()),
        "temper_max_tier": int(meta.get("temper_max_tier") or 3),
        "tempered": tempered,
        "awakened": awakened,
        "has_data": bool(clears or runs or marks or tempers or sockets or crafted)
        or any(a["kills"] for a in awakened),
    }


def _normalize_blueprints(raw: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    """Saved production chains and their runs (feature_state.blueprints, app v2.4.2+)."""
    state = _feature(raw, "blueprints", issues)

    def steps_of(entries: Any, field: str) -> list[dict[str, Any]]:
        result = []
        for entry in _ensure_list(entries, field, issues):
            if not isinstance(entry, dict):
                continue
            skill = str(entry.get("skill") or "")
            activity = str(entry.get("activity_key") or "")
            catalyst = entry.get("catalyst")
            result.append({
                "skill": skill,
                "skill_name": format_key(skill),
                "activity_key": activity,
                "activity_name": format_item_name(activity),
                "catalyst": str(catalyst) if catalyst else None,
                "catalyst_name": format_item_name(str(catalyst)) if catalyst else None,
            })
        return result

    blueprints = []
    for idx, bp in enumerate(_ensure_list(state.get("blueprints"), "feature_state.blueprints.blueprints", issues)):
        if not isinstance(bp, dict):
            continue
        blueprints.append({
            "id": str(bp.get("id") or idx),
            "name": str(bp.get("name") or f"#{idx + 1}"),
            "steps": steps_of(bp.get("steps"), f"feature_state.blueprints.blueprints[{idx}].steps"),
            "from_stock": [
                {"key": k, "name": format_item_name(k)}
                for k in _as_str_list(bp.get("from_stock"), f"feature_state.blueprints.blueprints[{idx}].from_stock", issues)
            ],
        })

    runs = []
    for run_id, run in _ensure_dict(state.get("runs"), "feature_state.blueprints.runs", issues).items():
        if not isinstance(run, dict):
            continue
        field = f"feature_state.blueprints.runs.{run_id}"
        steps = steps_of(run.get("steps"), f"{field}.steps")
        produced = [_safe_int(v, f"{field}.produced", issues) for v in _ensure_list(run.get("produced"), f"{field}.produced", issues)]
        step_index = _safe_int(run.get("step_index"), f"{field}.step_index", issues)
        plan = [_safe_int(v, f"{field}.plan", issues) for v in _ensure_list(run.get("plan"), f"{field}.plan", issues)]
        extra_plan = _ensure_list(run.get("extra_plan"), f"{field}.extra_plan", issues)
        extra_produced = _ensure_list(run.get("extra_produced"), f"{field}.extra_produced", issues)
        byproducts = []
        for idx, targets in enumerate(extra_plan):
            if not isinstance(targets, dict):
                continue
            made_map = extra_produced[idx] if idx < len(extra_produced) and isinstance(extra_produced[idx], dict) else {}
            for item, target in sorted(targets.items(), key=lambda kv: str(kv[0])):
                byproducts.append({
                    "step": idx,
                    "key": str(item),
                    "name": format_item_name(str(item)),
                    "made": _safe_int(made_map.get(item), f"{field}.extra_produced[{idx}].{item}", issues),
                    "target": _safe_int(target, f"{field}.extra_plan[{idx}].{item}", issues),
                })
        owner = str(run.get("owner") or "")
        pause_detail = run.get("pause_detail")
        runs.append({
            "id": str(run_id),
            "name": str(run.get("name") or run_id),
            "owner": owner,
            "owner_worker": int(owner.removeprefix("worker_")) if owner.startswith("worker_") and owner[7:].isdigit() else None,
            "status": str(run.get("status") or "running"),
            "pause_reason": run.get("pause_reason"),
            "pause_detail": format_key(str(pause_detail)) if pause_detail else None,
            "target": _safe_int(run.get("target"), f"{field}.target", issues),
            "made": produced[-1] if produced and len(produced) == len(steps) else 0,
            "step_index": step_index,
            "step_count": len(steps),
            "current_step": steps[step_index] if 0 <= step_index < len(steps) else None,
            "step_made": produced[step_index] if 0 <= step_index < len(produced) else 0,
            "step_plan": plan[step_index] if 0 <= step_index < len(plan) else 0,
            "byproducts": byproducts,
            "use_stock": bool(run.get("use_stock")),
            "is_elder": bool(run.get("is_elder")),
        })
    order = {"running": 0, "paused": 1, "finished": 2}
    runs.sort(key=lambda r: (order.get(r["status"], 3), r["name"]))
    return {
        "blueprints": blueprints,
        "runs": runs,
        "has_data": bool(blueprints or runs),
    }


def _normalize_hats(raw: dict[str, Any], flags: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    """Cosmetic hats (feature_state.hats, app v2.5+): crowns found and the hat worn."""
    state = _feature(raw, "hats", issues)
    meta = endgame_data.hats()
    crown_name = meta.get("crown_name") or {"en": "{value} Crown"}
    owned = set(_as_str_list(state.get("owned"), "feature_state.hats.owned", issues))
    equipped = state.get("equipped")
    chosen = bool(state.get("chosen"))
    best_floor = _safe_int(flags.get("tower_best_floor"), "flags.tower_best_floor", issues)
    tower_earned = best_floor >= int(meta.get("tower_summit_floor") or 1000)
    santa = meta.get("santa") or {}
    tower = meta.get("tower") or {}

    def names_for(hat_id: str) -> dict[str, str]:
        if hat_id == santa.get("id", "santa_hat"):
            return santa.get("name") or {"en": "Santa Hat"}
        if hat_id == tower.get("id", "tower_crown"):
            return tower.get("name") or {"en": "Tower Crown"}
        crown = next((c for c in meta.get("crowns") or [] if c.get("id") == hat_id), None)
        if crown:
            boss = endgame_data.boss_name(crown["boss"]) or format_key(crown["boss"])
            return {loc: text.replace("{value}", boss) for loc, text in crown_name.items()}
        return {"en": format_key(hat_id)}

    crowns = [
        {
            "id": c["id"],
            "names": names_for(c["id"]),
            "awakened": bool(c.get("awakened")),
            "owned": c["id"] in owned,
        }
        for c in meta.get("crowns") or [] if isinstance(c, dict) and c.get("id")
    ]
    known = {c["id"] for c in crowns}
    crowns += [
        {"id": h, "names": names_for(h), "awakened": False, "owned": True}
        for h in sorted(owned - known)
    ]
    # Same rule as Hats.worn(): before the first choice the old "show crown" switch decides.
    if not chosen:
        worn = tower.get("id", "tower_crown") if tower_earned and flags.get("show_crown", True) else None
    else:
        worn = str(equipped) if equipped else None
    return {
        "owned_count": sum(1 for c in crowns if c["owned"]),
        "crown_count": len(crowns),
        "crowns": crowns,
        "tower_crown": tower_earned,
        "tower_names": names_for(tower.get("id", "tower_crown")),
        "chosen": chosen,
        "worn": worn,
        "worn_names": names_for(worn) if worn else None,
        "has_data": bool(owned or chosen or tower_earned),
    }


def _normalize_repeat_stopped(raw: dict[str, Any], issues: list[Issue]) -> dict[str, Any]:
    """Repeat runs a death or loss cancelled, not yet reported by the collect summary."""
    state = _feature(raw, "repeat_stopped", issues)
    dungeon = _safe_int(state.get("dungeon_runs"), "feature_state.repeat_stopped.dungeon_runs", issues)
    boss = _safe_int(state.get("boss_fights"), "feature_state.repeat_stopped.boss_fights", issues)
    return {"dungeon_runs": dungeon, "boss_fights": boss, "has_data": dungeon > 0 or boss > 0}


KNOWN_EXPORT_KEYS = frozenset({
    "skillLevels", "skillXp", "inventory", "equipped", "flags",
    "pets", "coins", "questProgress", "farmingPatches", "sessions",
    "exported_at", "sig", "feature_state",
})


def load_save(path: str | Path) -> tuple[dict[str, Any], list[str]]:
    path = Path(path)
    try:
        with path.open(encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise SaveParseError(f"Invalid JSON file: {exc}") from exc
    except OSError as exc:
        raise SaveParseError(f"Could not read file: {exc}") from exc

    failures: list[str] = []
    parsed = _deep_parse(raw, failures=failures)
    if not isinstance(parsed, dict):
        raise SaveParseError("The file must contain a JSON object.")
    return parsed, failures


def normalize_save(
    raw: dict[str, Any],
    source_file: str = "",
    issues: list[Issue] | None = None,
    nested_failures: list[str] | None = None,
) -> dict[str, Any]:
    issues = list(issues or [])
    issues.extend(analyze_save(raw, nested_failures))

    if has_errors(issues):
        fatal = next(i for i in issues if i["level"] == "error")
        raise SaveParseError(fatal["message"], issues)

    flags = _ensure_dict(raw.get("flags"), "flags", issues)
    skill_levels = _ensure_dict(raw.get("skillLevels"), "skillLevels", issues)
    skill_xp = _ensure_dict(raw.get("skillXp"), "skillXp", issues)
    inventory = _ensure_dict(raw.get("inventory"), "inventory", issues)
    equipped = _ensure_dict(raw.get("equipped"), "equipped", issues)
    equipped_values = {v for v in equipped.values() if v}
    prestige_map = _ensure_dict(flags.get("skill_prestige"), "flags.skill_prestige", issues)
    fertilizer = _ensure_dict(flags.get("farming_fertilizer"), "flags.farming_fertilizer", issues)
    locked_items = {
        str(key) for key in _ensure_list(flags.get("locked_items"), "flags.locked_items", issues)
    }

    inventory_items = []
    for key, qty_raw in sorted(inventory.items()):
        qty = _safe_int(qty_raw, f"inventory.{key}", issues, default=-1)
        if qty <= 0:
            if qty < 0:
                continue
            continue
        item_key = str(key)
        inventory_items.append({
            "key": item_key,
            "name": format_item_name(item_key),
            "qty": qty,
            "category": categorize_item(item_key),
            "equipped": item_key in equipped_values,
            "locked": item_key in locked_items,
            "heirloom": is_heirloom_item(item_key),
        })

    all_skill_keys = set(skill_levels) | set(skill_xp)
    skills = []
    total_level = 0
    for key in sorted(all_skill_keys):
        level = _safe_int(skill_levels.get(key, 1), f"skillLevels.{key}", issues, default=1)
        xp = _safe_int(skill_xp.get(key, 0), f"skillXp.{key}", issues, default=0)
        total_level += level
        prog = xp_to_next_level(level, xp)
        skills.append({
            "key": str(key),
            "name": format_key(str(key)),
            "level": level,
            "xp": xp,
            "prestige": _safe_int(prestige_map.get(key, 0), f"skill_prestige.{key}", issues),
            **prog,
        })

    equipment = []
    for slot, item_key in equipped.items():
        equipment.append({
            "slot": str(slot),
            "slot_name": format_key(str(slot)),
            "key": item_key,
            "name": format_item_name(str(item_key)) if item_key else None,
        })

    story_quests = []
    for idx, q in enumerate(_ensure_list(raw.get("questProgress"), "questProgress", issues)):
        if not isinstance(q, dict):
            issues.append(issue(
                "warning", "invalid_quest_entry",
                f"Quest entry #{idx + 1} is not an object and was skipped.",
                field="questProgress",
                params={"index": idx + 1},
            ))
            continue
        quest_id = q.get("questId") or q.get("id") or f"unknown_{idx}"
        story_quests.append({
            "id": quest_id,
            "name": format_key(str(quest_id)),
            "progress": _safe_int(q.get("progress"), f"questProgress[{idx}].progress", issues),
            "completed": bool(q.get("completed")),
            "completed_at": q.get("completedAt"),
        })

    daily_quests = _build_flag_quests(
        flags.get("daily_quest_ids"),
        flags.get("daily_quest_progress"),
        flags.get("daily_quest_claimed"),
        "daily_quest", issues,
    )
    weekly_quests = _build_flag_quests(
        flags.get("weekly_quest_ids"),
        flags.get("weekly_quest_progress"),
        flags.get("weekly_quest_claimed"),
        "weekly_quest", issues,
    )
    guild_quests = _build_flag_quests(
        flags.get("guild_daily_ids"),
        flags.get("guild_daily_progress"),
        flags.get("guild_daily_claimed"),
        "guild_daily", issues,
    )

    sessions = []
    for idx, s in enumerate(_ensure_list(raw.get("sessions"), "sessions", issues)):
        if not isinstance(s, dict):
            issues.append(issue(
                "warning", "invalid_session_entry",
                f"Session entry #{idx + 1} is not an object and was skipped.",
                field="sessions",
                params={"index": idx + 1},
            ))
            continue
        frames = s.get("frames")
        if isinstance(frames, str):
            issues.append(issue(
                "warning", "unparsed_session_frames",
                f"Session #{idx + 1}: activity frames could not be read.",
                field="sessions",
                params={"index": idx + 1},
            ))
            frames = []
        elif not isinstance(frames, list):
            frames = []
        total_xp = sum(_safe_int(f.get("xp_gain"), f"sessions[{idx}].xp", issues) for f in frames if isinstance(f, dict))
        total_kills = sum(_safe_int(f.get("kills"), f"sessions[{idx}].kills", issues) for f in frames if isinstance(f, dict))
        sessions.append({
            "id": s.get("session_id"),
            "skill": s.get("skill_name"),
            "activity": s.get("activity_key"),
            "started_at": s.get("started_at"),
            "ends_at": s.get("ends_at"),
            "completed": s.get("completed"),
            "total_xp": total_xp,
            "total_kills": total_kills,
            "frame_count": len(frames),
            "is_worker": bool(s.get("is_worker_session")),
            "worker_slot": s.get("worker_slot"),
            "efficiency": s.get("efficiency_multiplier"),
        })

    pets_raw = raw.get("pets")
    pets: list[Any] = []
    if isinstance(pets_raw, list):
        pets = _normalize_pets(pets_raw)
    elif pets_raw is not None:
        issues.append(issue("warning", "invalid_pets", 'Field "pets" is not a list.', field="pets"))

    farming = []
    for idx, patch in enumerate(_ensure_list(raw.get("farmingPatches"), "farmingPatches", issues)):
        if isinstance(patch, dict):
            patch_no = patch.get("patchNumber", idx + 1)
            fert_key = fertilizer.get(str(patch_no), fertilizer.get(patch_no))
            farming.append({
                **patch,
                "fertilizer": fert_key,
            })
        else:
            issues.append(issue(
                "warning", "invalid_farming_patch",
                f"Farming patch #{idx + 1} was skipped.",
                field="farmingPatches",
                params={"index": idx + 1},
            ))

    notes = flags.get("player_notes")
    if isinstance(notes, str):
        notes = notes.strip() or None
    else:
        notes = None

    titles_raw = flags.get("unlocked_titles")
    if isinstance(titles_raw, list):
        unlocked_titles = [format_key(str(t)) for t in titles_raw]
        unlocked_title_keys = [str(t) for t in titles_raw]
    elif isinstance(titles_raw, (set, tuple)):
        unlocked_title_keys = [str(t) for t in titles_raw]
        unlocked_titles = [format_key(k) for k in unlocked_title_keys]
    else:
        unlocked_title_keys = []
        unlocked_titles = []

    loadouts = _normalize_loadouts(flags.get("armor_loadouts"), issues)
    enemy_kills = _ensure_dict(flags.get("enemy_kills"), "flags.enemy_kills", issues)
    dungeon_runs = _ensure_dict(flags.get("dungeon_runs"), "flags.dungeon_runs", issues)
    dungeon_last_runs = _normalize_dungeon_last_runs(flags.get("dungeon_last_run_stats"), issues)
    unlocked_dungeons = [
        {"key": str(k), "name": format_key(str(k))}
        for k in _ensure_list(flags.get("unlocked_dungeons"), "flags.unlocked_dungeons", issues)
    ]
    skilling_notes = {
        str(k): _safe_int(v, f"skilling_dungeon_notes.{k}", issues)
        for k, v in _ensure_dict(flags.get("skilling_dungeon_notes"), "flags.skilling_dungeon_notes", issues).items()
    }
    slayer_points = _safe_int(flags.get("slayer_points"), "flags.slayer_points", issues)
    combat_loadout = _normalize_combat_loadout(flags, issues)
    foretold_tasks = [
        task for task in (
            _normalize_slayer_task(entry)
            for entry in _ensure_list(flags.get("foretelled_tasks"), "flags.foretelled_tasks", issues)
        ) if task
    ]
    guild_reputation = _ensure_dict(flags.get("guild_reputation"), "flags.guild_reputation", issues)
    tower = {
        "current_floor": _safe_int(flags.get("tower_current_floor"), "flags.tower_current_floor", issues),
        "best_floor": _safe_int(flags.get("tower_best_floor"), "flags.tower_best_floor", issues),
        "milestones": [
            _safe_int(n, "flags.tower_milestones", issues)
            for n in _ensure_list(flags.get("tower_milestones"), "flags.tower_milestones", issues)
        ],
        "xp_bonus_pct": _safe_int(flags.get("tower_xp_bonus_pct"), "flags.tower_xp_bonus_pct", issues),
        "hp_bonus": _safe_int(flags.get("tower_hp_bonus"), "flags.tower_hp_bonus", issues),
        "coin_bonus_pct": _safe_int(flags.get("tower_coin_bonus_pct"), "flags.tower_coin_bonus_pct", issues),
        "attack_bonus": _safe_int(flags.get("tower_attack_bonus"), "flags.tower_attack_bonus", issues),
        "defense_bonus": _safe_int(flags.get("tower_defense_bonus"), "flags.tower_defense_bonus", issues),
    }
    touch_day = _safe_int(flags.get("monument_touch_day"), "flags.monument_touch_day", issues)
    monument = {
        "tier": _safe_int(flags.get("monument_tier"), "flags.monument_tier", issues),
        "fund": _safe_int(flags.get("monument_fund"), "flags.monument_fund", issues),
        "touch_day": touch_day,
        "touch_day_label": _format_boss_coin_day(touch_day),
    }
    farming_meta = _normalize_farming_meta(flags, issues)
    prayer = _normalize_prayer_pity(flags, issues)
    guild_meta = _normalize_guild_meta(flags, issues)
    elder_isle = _normalize_elder_isle(flags, issues)
    quest_resets = _normalize_quest_resets(flags, issues)
    game_backup = _normalize_game_backup(flags, issues)
    ui_preferences = _normalize_ui_preferences(flags, issues)
    seasonal = _normalize_seasonal(flags, issues)
    session_queue = _normalize_session_queue(flags.get("session_queue"), issues)
    hired_mercenaries = _normalize_hired_mercenaries(flags.get("hired_mercenaries"), issues)
    heirlooms = _normalize_heirlooms(flags, inventory, equipped_values, issues)
    enchanting = _normalize_enchanting(flags, equipped_values, issues)
    gear_presets = _normalize_gear_presets(flags.get("gear_presets"), issues)
    achievements = _normalize_achievements(flags, issues)
    raids = _normalize_raids(flags, enemy_kills, hired_mercenaries, issues)
    siege = _normalize_siege(flags, issues)
    pet_arena = _normalize_pet_arena(flags, issues)
    story = _normalize_story(flags, issues)
    trials = _normalize_trials(raw, enemy_kills, equipped_values, issues)
    blueprints = _normalize_blueprints(raw, issues)
    hats = _normalize_hats(raw, flags, issues)
    repeat_stopped = _normalize_repeat_stopped(raw, issues)
    seen_item_count = len(_as_str_list(flags.get("seen_item_keys"), "flags.seen_item_keys", issues))
    bulk_sell_receipts = _normalize_bulk_sell_receipts(flags.get("bulk_sell_receipts"), issues)
    recent_sessions = _ensure_list(flags.get("recent_sessions"), "flags.recent_sessions", issues)
    town_buildings = _ensure_dict(flags.get("town_building_tiers"), "flags.town_building_tiers", issues)
    house_bundle = _normalize_house_bundle(flags, issues)

    points_earned_map = _ensure_dict(
        flags.get("prestige_points_earned"), "flags.prestige_points_earned", issues,
    )
    prestige_nodes_raw = _ensure_dict(flags.get("prestige_nodes"), "flags.prestige_nodes", issues)
    prestige_nodes_map: dict[str, list[str]] = {}
    for skill_key, node_ids in prestige_nodes_raw.items():
        if isinstance(node_ids, list):
            prestige_nodes_map[str(skill_key)] = [str(node_id) for node_id in node_ids]
        else:
            issues.append(issue(
                "warning", "invalid_prestige_nodes",
                f'Prestige nodes for "{skill_key}" are not a list – skipped.',
                field=f"flags.prestige_nodes.{skill_key}",
            ))

    respec_at_map = {
        str(skill_key): _safe_int(
            value, f"flags.prestige_last_respec_at.{skill_key}", issues,
        )
        for skill_key, value in _ensure_dict(
            flags.get("prestige_last_respec_at"), "flags.prestige_last_respec_at", issues,
        ).items()
    }
    xp_boost_map = {
        str(skill_key): _safe_int(
            value, f"flags.prestige_xp_boosts.{skill_key}", issues,
        )
        for skill_key, value in _ensure_dict(
            flags.get("prestige_xp_boosts"), "flags.prestige_xp_boosts", issues,
        ).items()
    }
    level_map = {
        str(key): _safe_int(value, f"skillLevels.{key}", issues, default=1)
        for key, value in skill_levels.items()
    }
    prestige_map_int = {
        str(key): _safe_int(value, f"flags.skill_prestige.{key}", issues)
        for key, value in prestige_map.items()
    }
    points_earned_int = {
        str(key): _safe_int(value, f"flags.prestige_points_earned.{key}", issues)
        for key, value in points_earned_map.items()
    }
    prestige = build_prestige_bundle(
        skill_levels=level_map,
        skill_prestige=prestige_map_int,
        points_earned=points_earned_int,
        prestige_nodes=prestige_nodes_map,
        respec_at=respec_at_map,
        xp_boosts=xp_boost_map,
        character_race=flags.get("character_race"),
        ironman=bool(flags.get("ironman")),
    )

    coins = _safe_int(raw.get("coins"), "coins", issues)
    inventory_coins = _safe_int(inventory.get("coins"), "inventory.coins", issues)

    if not flags.get("character_name"):
        issues.append(issue(
            "warning", "missing_character_name",
            "No character name found in save.",
            field="flags.character_name",
        ))

    dungeon_stats_raw = _ensure_dict(
        flags.get("dungeon_last_run_stats"), "flags.dungeon_last_run_stats", issues,
    )
    dungeon_stats: dict[str, dict[str, Any]] = {}
    for key, stats in dungeon_stats_raw.items():
        if not isinstance(stats, dict):
            continue
        dungeon_stats[str(key)] = {
            "food_consumed": _safe_int(
                stats.get("food_consumed"), f"flags.dungeon_last_run_stats.{key}.food_consumed", issues,
            ),
            "kill_count": _safe_int(
                stats.get("kill_count"), f"flags.dungeon_last_run_stats.{key}.kill_count", issues,
            ),
            "survived": bool(stats.get("survived")),
        }

    workers: list[dict[str, Any]] = []
    for slot, flag_key in ((1, "hired_worker"), (2, "hired_worker_2")):
        worker = flags.get(flag_key)
        if isinstance(worker, dict) and worker:
            tier = worker.get("tier")
            workers.append({
                "slot": slot,
                "tier": tier,
                "tier_name": format_key(str(tier)) if tier else None,
                "daily_name": worker.get("daily_name"),
                "name": worker.get("daily_name"),
                "session_queue": _ensure_list(
                    worker.get("session_queue"), f"flags.{flag_key}.session_queue", issues,
                ),
                "queue": _ensure_list(
                    worker.get("session_queue"), f"flags.{flag_key}.session_queue", issues,
                ),
            })

    carnival_cooldowns = {
        "ring_toss": flags.get("carnival_ring_toss_cooldown_at"),
        "hammer_strike": flags.get("carnival_hammer_strike_cooldown_at"),
        "potion_sequence": flags.get("carnival_potion_sequence_cooldown_at"),
        "item_appraisal": flags.get("carnival_item_appraisal_cooldown_at"),
        "shell_game": flags.get("carnival_shell_game_cooldown_at"),
        "higher_lower": flags.get("carnival_higher_lower_cooldown_at"),
    }

    titles_flag = flags.get("unlocked_titles")
    if titles_flag is not None and not isinstance(titles_flag, list):
        issues.append(issue(
            "warning", "invalid_titles_list",
            'Field "flags.unlocked_titles" is not a list.',
            field="flags.unlocked_titles",
        ))
        titles_flag = []
    if isinstance(titles_flag, list):
        unlocked_title_keys = [str(t) for t in titles_flag]
        unlocked_titles = [format_key(str(t)) for t in titles_flag]

    # Deduplizieren (gleicher code+field+message)
    seen = set()
    unique_issues: list[Issue] = []
    for item in issues:
        key = (item["level"], item["code"], item.get("field"), item["message"])
        if key not in seen:
            seen.add(key)
            unique_issues.append(item)

    warning_count = sum(1 for i in unique_issues if i["level"] == "warning")
    info_count = sum(1 for i in unique_issues if i["level"] == "info")

    return {
        "character": {
            "name": flags.get("character_name"),
            "gender": flags.get("character_gender"),
            "race": flags.get("character_race"),
            "hp": flags.get("current_hp"),
            "active_potion": flags.get("active_potion_key"),
            "active_spell": flags.get("active_spell"),
            "active_weapon_slot": flags.get("active_weapon_slot"),
            "active_blessing": flags.get("active_blessing_key"),
            "blessing_expires_at": flags.get("active_blessing_expires_at"),
            "xp_boost_expires_at": _safe_int(
                flags.get("xp_boost_expires_at"), "flags.xp_boost_expires_at", issues,
            ),
            "xp_boost_last_purchase_at": _safe_int(
                flags.get("xp_boost_last_purchase_at"), "flags.xp_boost_last_purchase_at", issues,
            ),
            "theme": flags.get("theme_preference"),
            "ironman": bool(flags.get("ironman")),
            "title": flags.get("equipped_title"),
            "title_name": format_key(str(flags.get("equipped_title"))) if flags.get("equipped_title") else None,
            "equipped_title": flags.get("equipped_title"),
            "unlocked_titles": unlocked_titles,
            "unlocked_title_keys": unlocked_title_keys,
            "notes": notes,
            "player_notes": notes or flags.get("player_notes"),
            "character_created_at": _safe_int(
                flags.get("character_created_at"), "flags.character_created_at", issues,
            ),
            "shop_keep_one_of_each": bool(flags.get("shop_keep_one_of_each")),
            "island_name": story["island_name"],
            "race_last_changed_at": _safe_int(
                flags.get("race_last_changed_at"), "flags.race_last_changed_at", issues,
            ),
            "ironman_race_locked": bool(flags.get("ironman_race_locked")),
            "seen_item_count": seen_item_count,
        },
        "skills": skills,
        "inventory": inventory_items,
        "equipment": equipment,
        "loadouts": loadouts,
        "quests": {
            "story": story_quests,
            "daily": daily_quests,
            "weekly": weekly_quests,
            "guild": guild_quests,
            "weekly_bonus_claimed": bool(flags.get("weekly_bonus_claimed")),
            "resets": quest_resets,
        },
        "combat": {
            "enemy_kills": enemy_kills,
            "dungeon_runs": dungeon_runs,
            "dungeon_last_runs": dungeon_last_runs,
            "unlocked_dungeons": unlocked_dungeons,
            "skilling_notes": skilling_notes,
            "slayer_task": _normalize_slayer_task(flags.get("active_slayer_task")),
            "slayer_points": slayer_points,
            "foretold_tasks": foretold_tasks,
            "loadout": combat_loadout,
            "pending_slayer_dungeon": (
                {
                    "key": str(flags.get("pending_slayer_dungeon_key")),
                    "name": flags.get("pending_slayer_dungeon_name")
                    or format_key(str(flags.get("pending_slayer_dungeon_key"))),
                }
                if flags.get("pending_slayer_dungeon_key") else None
            ),
        },
        "guild_reputation": guild_reputation,
        "pets": pets,
        "farming": farming,
        "farming_fertilizer": fertilizer,
        "farming_meta": farming_meta,
        "workers": workers,
        "tower": tower,
        "monument": monument,
        "prayer": prayer,
        "guild_meta": guild_meta,
        "elder_isle": elder_isle,
        "seasonal": {
            "tokens_by_event": _ensure_dict(
                flags.get("seasonal_tokens_by_event"), "flags.seasonal_tokens_by_event", issues,
            ),
            "active_event_id": flags.get("seasonal_bounty_event_id"),
            "bounty_slots": _ensure_list(flags.get("seasonal_bounty_slots"), "flags.seasonal_bounty_slots", issues),
            "bounty_progress": _ensure_dict(
                flags.get("seasonal_bounty_progress"), "flags.seasonal_bounty_progress", issues,
            ),
            "bounty_cooldowns": _ensure_dict(
                flags.get("seasonal_bounty_slot_cooldown"), "flags.seasonal_bounty_slot_cooldown", issues,
            ),
            "minigame_cooldown_at": flags.get("seasonal_minigame_cooldown_at"),
            "minigame_easy_mode": bool(flags.get("seasonal_minigame_easy_mode")),
            "banners_earned": _ensure_list(flags.get("seasonal_banners_earned"), "flags.seasonal_banners_earned", issues),
            "event_id": flags.get("seasonal_bounty_event_id"),
            "tokens": {
                str(k): _safe_int(v, f"seasonal_tokens.{k}", issues)
                for k, v in _ensure_dict(
                    flags.get("seasonal_tokens_by_event"), "flags.seasonal_tokens_by_event", issues,
                ).items()
            },
            "bounties": seasonal.get("bounties", []),
            "banners": seasonal.get("banners", []),
            "boss_tokens_today": seasonal.get("boss_tokens_today", 0),
            "boss_token_day": seasonal.get("boss_token_day", 0),
            "boss_token_day_label": seasonal.get("boss_token_day_label"),
            "market_purchases": seasonal.get("market_purchases", []),
            "reward_tiers_claimed": seasonal.get("reward_tiers_claimed", {}),
            "bounty_next_reset_at": _safe_int(
                flags.get("seasonal_bounty_next_reset_at"), "flags.seasonal_bounty_next_reset_at", issues,
            ),
            "bounty_daily_stamp": _safe_int(
                flags.get("seasonal_bounty_daily_stamp"), "flags.seasonal_bounty_daily_stamp", issues,
            ),
        },
        "mercenaries": hired_mercenaries,
        "heirlooms": heirlooms,
        "enchanting": enchanting,
        "gear_presets": gear_presets,
        "achievements": achievements,
        "raids": raids,
        "siege": siege,
        "pet_arena": pet_arena,
        "story": story,
        "trials": trials,
        "blueprints": blueprints,
        "hats": hats,
        "repeat_stopped": repeat_stopped,
        "bulk_sell_receipts": bulk_sell_receipts,
        "game_backup": game_backup,
        "preferences": ui_preferences,
        "carnival": _normalize_carnival(flags, carnival_cooldowns, issues),
        "titles": {
            "unlocked": unlocked_title_keys,
            "equipped": flags.get("equipped_title"),
        },
        "expeditions": {
            "unlocked": _ensure_list(flags.get("unlocked_dungeons"), "flags.unlocked_dungeons", issues),
            "notes": _ensure_dict(flags.get("skilling_dungeon_notes"), "flags.skilling_dungeon_notes", issues),
            "pity": _ensure_dict(flags.get("expedition_pity_runs"), "flags.expedition_pity_runs", issues),
        },
        "dungeon_stats": dungeon_stats,
        "session_queue": session_queue,
        "recent_sessions": recent_sessions,
        "sessions": sessions,
        "town_buildings": town_buildings,
        "house": house_bundle["layout"],
        "house_draft": house_bundle["draft"],
        "house_blueprints": house_bundle["blueprints"],
        "prestige": prestige,
        "meta": {
            "source_file": source_file,
            "exported_at": raw.get("exported_at"),
            "coins": coins,
            "inventory_coins": inventory_coins,
            "total_level": total_level,
            "item_count": len(inventory_items),
            "total_items": sum(i["qty"] for i in inventory_items),
            "version_code": flags.get("last_seen_version_code"),
            "signed": bool(raw.get("sig")),
            "import_report": unique_issues,
            "import_summary": {
                "ok": True,
                "warnings": warning_count,
                "infos": info_count,
            },
        },
        # Unbekannte Top-Level-Felder für spätere Auswertung durchreichen
        "extensions": {
            k: raw[k] for k in raw if k not in KNOWN_EXPORT_KEYS
        } if isinstance(raw, dict) else {},
    }


def _build_flag_quests(
    ids: Any,
    progress: Any,
    claimed: Any,
    label: str,
    issues: list[Issue],
) -> list[dict[str, Any]]:
    id_list = ids if isinstance(ids, list) else []
    if ids is not None and not isinstance(ids, list):
        issues.append(issue(
            "warning", "invalid_quest_ids",
            f"Quest IDs ({label}) are not a list.",
            field=label,
            params={"label": label},
        ))
    progress_map = progress if isinstance(progress, dict) else {}
    if progress is not None and not isinstance(progress, dict):
        issues.append(issue(
            "warning", "invalid_quest_progress",
            f"Quest progress ({label}) is not an object.",
            field=label,
            params={"label": label},
        ))
    claimed_list = claimed if isinstance(claimed, list) else []
    claimed_set = set(claimed_list)

    result = []
    for qid in id_list:
        qid_str = str(qid)
        result.append({
            "id": qid_str,
            "name": format_key(qid_str),
            "progress": _safe_int(progress_map.get(qid), f"{label}.{qid_str}", issues),
            "claimed": qid_str in claimed_set or qid in claimed_set,
        })
    return result


def parse_save_file(path: str | Path) -> tuple[dict[str, Any], list[Issue]]:
    path = Path(path)
    raw, failures = load_save(path)
    data = normalize_save(raw, source_file=path.name, nested_failures=failures)
    return data, data["meta"]["import_report"]
