#!/usr/bin/env python3
"""Download recipe JSON assets from the Idle Fantasy game repository."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = "tristinbaker/IdleFantasy"
BRANCH = "main"
DATA_PREFIX = f"app/src/main/assets/data/recipes"
ASSETS_PREFIX = "app/src/main/assets/data"
RAW_BASE = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"

RECIPE_FILES = (
    "smithing.json",
    "crafting.json",
    "cooking.json",
    "fletching.json",
    "herblore.json",
    "construction.json",
    "enchanting.json",
)

KOTLIN_PREFIX = "app/src/main/kotlin/com/fantasyidler"
RES_PREFIX = "app/src/main/res"
PLAYER_MODELS = f"{KOTLIN_PREFIX}/data/model/PlayerModels.kt"
ACHIEVEMENT_RULES = f"{KOTLIN_PREFIX}/ui/viewmodel/AchievementRules.kt"
HIDDEN_CATALOG = f"{KOTLIN_PREFIX}/ui/viewmodel/HiddenAchievementCatalog.kt"
HIDDEN_CONSTANTS = f"{KOTLIN_PREFIX}/repository/HiddenAchievements.kt"
STRING_LOCALES = {"en": "values", "de": "values-de"}
ENCHANT_EFFECTS = ("accuracy", "power", "defense", "vitality", "conservation", "efficiency", "wisdom", "empowered")
FEATURE_STATE = f"{KOTLIN_PREFIX}/data/model/FeatureState.kt"
HARD_MODE = f"{KOTLIN_PREFIX}/data/model/HardMode.kt"
TEMPERING = f"{KOTLIN_PREFIX}/data/model/Tempering.kt"
BLUEPRINT = f"{KOTLIN_PREFIX}/data/model/Blueprint.kt"
# feature_state key -> (source file, @Serializable class holding that feature's state)
HATS = f"{KOTLIN_PREFIX}/data/model/Hats.kt"
REPEAT_STOPPED = f"{KOTLIN_PREFIX}/data/model/RepeatStopped.kt"
TOWER_SCALING = f"{KOTLIN_PREFIX}/simulator/TowerScaling.kt"
FEATURE_CLASSES = {
    "hard_mode": (HARD_MODE, "HardModeState"),
    "blueprints": (BLUEPRINT, "BlueprintState"),
    "hats": (HATS, "HatsState"),
    "repeat_stopped": (REPEAT_STOPPED, "RepeatStopped"),
}
# feature_state key -> nested @Serializable classes stored inside it (same source file), so
# new fields deeper in a feature also reach save_schema.json and test_save_schema.py.
FEATURE_NESTED_CLASSES = {
    "blueprints": ("Blueprint", "BlueprintRun", "BlueprintStep"),
}
ENCHANT_QUALITIES = ("faint", "steady", "strong", "perfect")
ENCHANT_TIERS = ("minor", "lesser", "greater", "grand", "mythic", "legendary")

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "game_data" / "recipes"
HEIRLOOMS_PATH = ROOT / "game_data" / "heirlooms.json"
MANIFEST = ROOT / "game_data" / "manifest.json"
ENDGAME_PATH = ROOT / "game_data" / "endgame.json"
SCHEMA_PATH = ROOT / "game_data" / "save_schema.json"


RETRYABLE_HTTP_CODES = frozenset({403, 429, 500, 502, 503, 504})
MAX_HTTP_ATTEMPTS = 5


def _request_headers(url: str) -> dict[str, str]:
    headers = {"User-Agent": "idle-fantasy-viewer-sync"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _fetch(url: str, *, timeout: int = 60) -> bytes:
    last_error: Exception | None = None
    for attempt in range(1, MAX_HTTP_ATTEMPTS + 1):
        req = urllib.request.Request(url, headers=_request_headers(url))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in RETRYABLE_HTTP_CODES or attempt == MAX_HTTP_ATTEMPTS:
                raise
        except urllib.error.URLError as exc:
            last_error = exc
            if attempt == MAX_HTTP_ATTEMPTS:
                raise
        delay = min(2 ** attempt, 30)
        print(f"  retry {attempt}/{MAX_HTTP_ATTEMPTS} in {delay}s ({last_error})")
        time.sleep(delay)
    raise SystemExit(f"Failed to fetch {url}") from last_error


def _resolve_sha() -> str:
    """Resolve upstream main SHA without the REST API (avoids shared-runner rate limits)."""
    url = f"https://github.com/{REPO}.git"
    try:
        proc = subprocess.run(
            ["git", "ls-remote", url, f"refs/heads/{BRANCH}"],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or exc.stdout or "").strip()
        raise SystemExit(f"Failed to resolve upstream ref via git ls-remote: {stderr}") from exc
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        raise SystemExit(f"Upstream branch {BRANCH} not found in {REPO}")
    return lines[0].split()[0]


def _heirlooms_from_equipment(equipment: dict[str, object]) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for key, entry in equipment.items():
        if not isinstance(entry, dict):
            continue
        skill = entry.get("heirloom_skill")
        if not skill:
            continue
        result[str(key)] = {"skill": str(skill)}
    return dict(sorted(result.items()))


def _fetch_text(path: str) -> str:
    url = f"{RAW_BASE}/{path}"
    try:
        return _fetch(url).decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Failed to download {path}: HTTP {exc.code}") from exc


def _fetch_json(path: str) -> object:
    return json.loads(_fetch_text(path))


def _android_string(value: str) -> str:
    """Android resource text -> plain text with {value}/{value2} placeholders."""
    text = value.replace("\\'", "'").replace('\\"', '"').replace("\\n", "\n")
    text = re.sub(r"%1\$[ds]", "{value}", text)
    text = re.sub(r"%2\$[ds]", "{value2}", text)
    return text.replace("%%", "%").strip()


def _parse_strings(xml_text: str) -> dict[str, str]:
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml_text)
    return {
        str(el.get("name")): _android_string("".join(el.itertext()))
        for el in root.findall("string")
        if el.get("name")
    }


def _localized(strings: dict[str, dict[str, str]], name: str) -> dict[str, str]:
    out = {}
    for locale, table in strings.items():
        if name in table:
            out[locale] = table[name]
    return out


def _class_body(source: str, name: str, filename: str) -> str:
    match = re.search(rf"data class {name}\((.*?)\n\)", source, re.S)
    if not match:
        raise SystemExit(f"{name} not found in {filename}")
    return match.group(1)


def _field_names(body: str) -> list[str]:
    names = []
    for line in body.splitlines():
        line = line.strip()
        if line.startswith(("/*", "*", "//")):
            continue
        match = re.match(r'(?:@SerialName\("([^"]+)"\)\s*)?val\s+(\w+)\s*:', line)
        if match:
            names.append(match.group(1) or match.group(2))
    return sorted(set(names))


def save_schema_from_models(source: str) -> dict[str, list[str]]:
    """Serialized field names of PlayerExport (top level) and PlayerFlags from PlayerModels.kt."""
    return {
        "top_level": _field_names(_class_body(source, "PlayerExport", "PlayerModels.kt")),
        "flags": _field_names(_class_body(source, "PlayerFlags", "PlayerModels.kt")),
    }


def feature_schema(feature_keys_src: str) -> dict[str, list[str]]:
    """feature_state keys (FeatureKeys in FeatureState.kt) -> serialized fields of their class.

    A key without an entry in FEATURE_CLASSES maps to an empty list, so a new feature still
    shows up in the schema and fails test_save_schema.py until the viewer learns it.
    """
    body = re.search(r"object FeatureKeys\s*\{(.*?)\n\}", feature_keys_src, re.S)
    if not body:
        raise SystemExit("FeatureKeys not found in FeatureState.kt")
    result: dict[str, list[str]] = {}
    for key in re.findall(r'const val \w+\s*=\s*"([^"]+)"', body.group(1)):
        if key in FEATURE_CLASSES:
            path, class_name = FEATURE_CLASSES[key]
            result[key] = _field_names(_class_body(_fetch_text(path), class_name, path))
        else:
            result[key] = []
    return result


def feature_class_schema() -> dict[str, dict[str, list[str]]]:
    """Fields of the nested classes inside each feature (see FEATURE_NESTED_CLASSES)."""
    result: dict[str, dict[str, list[str]]] = {}
    for key, class_names in FEATURE_NESTED_CLASSES.items():
        path = FEATURE_CLASSES[key][0]
        source = _fetch_text(path)
        result[key] = {name: _field_names(_class_body(source, name, path)) for name in class_names}
    return result


def achievements_from_sources(
    rules_src: str, catalog_src: str, constants_src: str, strings: dict[str, dict[str, str]],
) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    rule_constants = dict(re.findall(r'const val (\w+)\s*=\s*"([^"]+)"', rules_src))
    for ach_id, group_literal, group_const, name_res, desc_res, emoji in re.findall(
        r'def\(\s*"(\w+)",\s*(?:"([^"]+)"|(\w+)),\s*R\.string\.(\w+),\s*R\.string\.(\w+),\s*"([^"]+)"',
        rules_src,
    ):
        group = group_literal or rule_constants.get(group_const, group_const)
        result.append({
            "id": ach_id, "group": group, "emoji": emoji, "hidden": False,
            "name": _localized(strings, name_res), "desc": _localized(strings, desc_res),
        })
    constants = dict(re.findall(r'const val (\w+)\s*=\s*"([^"]+)"', constants_src))
    for const, name_res, desc_res, emoji in re.findall(
        r'HiddenAchievementDefinition\(\s*H\.(\w+),\s*R\.string\.(\w+),\s*R\.string\.(\w+),\s*"([^"]+)"',
        catalog_src,
    ):
        if const not in constants:
            continue
        result.append({
            "id": constants[const], "group": "Hidden", "emoji": emoji, "hidden": True,
            "name": _localized(strings, name_res), "desc": _localized(strings, desc_res),
        })
    if not result:
        raise SystemExit("No achievements parsed – upstream source layout changed?")
    return result


def build_endgame(strings: dict[str, dict[str, str]]) -> dict[str, object]:
    mercs = _fetch_json(f"{ASSETS_PREFIX}/mercenaries.json")
    bosses = _fetch_json(f"{ASSETS_PREFIX}/raid_bosses.json")
    siege = _fetch_json(f"{ASSETS_PREFIX}/siege.json")
    pets = _fetch_json(f"{ASSETS_PREFIX}/pets.json")
    if not (isinstance(mercs, list) and isinstance(bosses, dict) and isinstance(siege, dict) and isinstance(pets, dict)):
        raise SystemExit("Unexpected shape of mercenaries/raid_bosses/siege/pets JSON")
    achievements = achievements_from_sources(
        _fetch_text(ACHIEVEMENT_RULES), _fetch_text(HIDDEN_CATALOG), _fetch_text(HIDDEN_CONSTANTS), strings,
    )
    trials = build_trials(strings)
    hats = build_hats(strings, trials)
    return {
        "hats": hats,
        "achievements": achievements,
        "trials": trials,
        "enchant_effects": {k: _localized(strings, f"enchant_effect_{k}") for k in ENCHANT_EFFECTS},
        "enchant_tiers": {k: _localized(strings, f"enchant_tier_{k}") for k in ENCHANT_TIERS},
        "enchant_qualities": {k: _localized(strings, f"enchant_quality_{k}") for k in ENCHANT_QUALITIES},
        "mercenaries": {
            str(m["id"]): {
                "name": m.get("display_name"), "emoji": m.get("emoji"),
                "tier": m.get("tier"), "combat_style": m.get("combat_style"),
            }
            for m in mercs if isinstance(m, dict) and m.get("id")
        },
        "raid_bosses": {
            str(key): {
                "name": b.get("display_name"), "emoji": b.get("emoji"),
                "combat_level_required": b.get("combat_level_required"),
            }
            for key, b in bosses.items() if isinstance(b, dict) and b.get("raid")
        },
        "bosses": {
            str(key): {"name": b.get("display_name"), "emoji": b.get("emoji")}
            for key, b in bosses.items() if isinstance(b, dict)
        },
        "siege_factions": {
            str(f["id"]): {
                "name": _localized(strings, f"siege_faction_{f['id']}_name"),
                "emoji": f.get("emoji"), "threat_min": f.get("threat_min"), "warlord": f.get("warlord"),
            }
            for f in siege.get("factions", []) if isinstance(f, dict) and f.get("id")
        },
        "pets": {
            str(key): {"name": p.get("display_name"), "emoji": p.get("emoji"), "rarity": p.get("rarity")}
            for key, p in pets.items() if isinstance(p, dict)
        },
    }


def build_trials(strings: dict[str, dict[str, str]]) -> dict[str, object]:
    """Hard Mode (Trials) ladder, Awakened bosses and Tempering constants."""
    hard_src = _fetch_text(HARD_MODE)
    temper_src = _fetch_text(TEMPERING)
    ladder_match = re.search(r"val LADDER: List<String> = listOf\((.*?)\)", hard_src, re.S)
    if not ladder_match:
        raise SystemExit("HardMode.LADDER not found")
    ladder = []
    for rung, key in enumerate(re.findall(r'"(\w+)"', ladder_match.group(1)), start=1):
        base = key.removeprefix("hard_")
        hard = _fetch_json(f"{ASSETS_PREFIX}/dungeons_hard/{key}.json")
        try:
            base_data = _fetch_json(f"{ASSETS_PREFIX}/dungeons/{base}.json")
        except SystemExit:
            base_data = {}
        name = base_data.get("display_name") if isinstance(base_data, dict) else None
        ladder.append({
            "key": key,
            "rung": rung,
            "name": name or base.replace("_", " ").title(),
            "clear_kills": hard.get("clear_kills") if isinstance(hard, dict) else None,
            "recommended_level": hard.get("recommended_level") if isinstance(hard, dict) else None,
        })
    awakened_data = _fetch_json(f"{ASSETS_PREFIX}/raid_bosses_awakened.json")
    awakened = []
    for boss_key, awakened_key, effigy, core, gem, base_item, awakened_item in re.findall(
        r'AwakenedBoss\("(\w+)",\s*"(\w+)",\s*"(\w+)",\s*"(\w+)",\s*"(\w+)",\s*"(\w+)",\s*"(\w+)"\)',
        hard_src,
    ):
        meta = awakened_data.get(awakened_key, {}) if isinstance(awakened_data, dict) else {}
        awakened.append({
            "key": awakened_key, "boss": boss_key, "name": meta.get("display_name"),
            "emoji": meta.get("emoji"), "gem": gem, "awakened_item": awakened_item,
        })

    def const_int(src: str, name: str, default: int) -> int:
        match = re.search(rf"const val {name}\s*=\s*(\d+)", src)
        return int(match.group(1)) if match else default

    stones = re.search(r"val STONES: List<String> = listOf\((.*?)\)", temper_src, re.S)
    return {
        "ladder": ladder,
        "mark_clears": const_int(hard_src, "MARK_CLEARS", 30),
        "awakened": awakened,
        "gems": {
            gem: {"stat": stat, "amount": int(amount)}
            for gem, stat, amount in re.findall(r'BossGem\("(\w+)",\s*"(\w+)",\s*(\d+)\)', hard_src)
        },
        "temper_max_tier": const_int(temper_src, "MAX_TIER", 3),
        "temper_pct_per_tier": const_int(temper_src, "PCT_PER_TIER", 10),
        "temper_stones": re.findall(r'"(\w+)"', stones.group(1)) if stones else [],
        "title": _localized(strings, "trials_title"),
    }


def build_hats(strings: dict[str, dict[str, str]], trials: dict[str, object]) -> dict[str, object]:
    """Cosmetic hats (v2.5): every hat id in picker order and the boss each crown drops from."""
    src = _fetch_text(HATS)
    bosses_match = re.search(r"CROWN_BOSSES = listOf\((.*?)\)", src, re.S)
    if not bosses_match:
        raise SystemExit("Hats.CROWN_BOSSES not found")
    crown_bosses = re.findall(r'"(\w+)"', bosses_match.group(1))
    summit = re.search(r"const val SUMMIT_FLOOR\s*=\s*([\d_]+)", _fetch_text(TOWER_SCALING))
    crowns = [{"id": f"crown_{boss}", "boss": boss, "awakened": False} for boss in crown_bosses]
    crowns += [
        {"id": f"crown_awakened_{a['boss']}", "boss": a["key"], "awakened": True}
        for a in trials.get("awakened", []) if isinstance(a, dict)
    ]
    return {
        "santa": {"id": "santa_hat", "name": _localized(strings, "hat_santa_hat")},
        "tower": {"id": "tower_crown", "name": _localized(strings, "hat_tower_crown")},
        "crowns": crowns,
        "crown_name": _localized(strings, "hat_crown_name"),
        "tower_summit_floor": int(summit.group(1).replace("_", "")) if summit else 1000,
    }


def _write_json(path: Path, payload: object) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sha = _resolve_sha()
    synced: list[str] = []

    for name in RECIPE_FILES:
        url = f"{RAW_BASE}/{DATA_PREFIX}/{name}"
        try:
            payload = _fetch(url)
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"Failed to download {name}: HTTP {exc.code}") from exc
        json.loads(payload)
        (OUT_DIR / name).write_bytes(payload)
        synced.append(name)
        print(f"  {name}")

    equipment_url = f"{RAW_BASE}/{ASSETS_PREFIX}/equipment.json"
    try:
        equipment_payload = _fetch(equipment_url)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Failed to download equipment.json: HTTP {exc.code}") from exc
    equipment = json.loads(equipment_payload)
    if not isinstance(equipment, dict):
        raise SystemExit("equipment.json is not an object")
    heirlooms = _heirlooms_from_equipment(equipment)
    HEIRLOOMS_PATH.write_text(
        json.dumps(heirlooms, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"  heirlooms.json ({len(heirlooms)} items)")

    strings = {
        locale: _parse_strings(_fetch_text(f"{RES_PREFIX}/{folder}/strings.xml"))
        for locale, folder in STRING_LOCALES.items()
    }
    endgame = build_endgame(strings)
    _write_json(ENDGAME_PATH, endgame)
    print(f"  endgame.json ({len(endgame['achievements'])} achievements)")

    schema = save_schema_from_models(_fetch_text(PLAYER_MODELS))
    schema["features"] = feature_schema(_fetch_text(FEATURE_STATE))
    schema["feature_classes"] = feature_class_schema()
    _write_json(SCHEMA_PATH, schema)
    print(f"  save_schema.json ({len(schema['flags'])} flag keys)")

    manifest_body = (
        json.dumps(
            {
                "source_repo": f"https://github.com/{REPO}",
                "source_ref": BRANCH,
                "source_sha": sha,
                "synced_at": datetime.now(timezone.utc).isoformat(),
                "files": synced,
                "heirlooms_file": "heirlooms.json",
                "heirlooms_count": len(heirlooms),
                "endgame_file": "endgame.json",
                "save_schema_file": "save_schema.json",
            },
            indent=2,
        )
        + "\n"
    )
    with MANIFEST.open("w", encoding="utf-8", newline="\n") as manifest_file:
        manifest_file.write(manifest_body)
    print(f"Synced {len(synced)} recipe files -> {OUT_DIR}")
    print(f"Heirlooms -> {HEIRLOOMS_PATH}")
    print(f"Manifest: {MANIFEST} (sha {sha[:12]})")


if __name__ == "__main__":
    main()
