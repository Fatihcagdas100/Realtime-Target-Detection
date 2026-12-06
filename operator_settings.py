import json
import os
from pathlib import Path

from app_config import PROJECT_ROOT, RETICLE_X_NORMALIZED, RETICLE_Y_NORMALIZED
from communication.search_settings import SearchSettings


SETTINGS_PATH = PROJECT_ROOT / "configs" / "operator_settings.json"


def _valid_reticle(value):
    return (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and all(isinstance(item, (int, float)) for item in value)
        and all(0.0 <= float(item) <= 1.0 for item in value)
    )


def load_reticle_normalized(path=SETTINGS_PATH):
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        value = data.get("reticle_normalized")
        if _valid_reticle(value):
            return float(value[0]), float(value[1])
    except (OSError, ValueError, TypeError):
        pass
    return RETICLE_X_NORMALIZED, RETICLE_Y_NORMALIZED


def _read_settings(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write_settings(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def save_reticle_normalized(value, path=SETTINGS_PATH):
    if not _valid_reticle(value):
        raise ValueError("Nişangah koordinatı 0..1 aralığında iki sayı olmalı.")
    data = _read_settings(path)
    data["reticle_normalized"] = [float(value[0]), float(value[1])]
    _write_settings(path, data)


def load_search_settings(path=SETTINGS_PATH):
    """Kayıtlı tarama ayarı; yoksa/bozuksa firmware varsayılanı."""
    stored = SearchSettings.from_dict(_read_settings(path).get("search"))
    return stored or SearchSettings()


def save_search_settings(settings, path=SETTINGS_PATH):
    settings.validate()
    data = _read_settings(path)
    data["search"] = settings.to_dict()
    _write_settings(path, data)


def load_stage2_wait_seconds(path=SETTINGS_PATH):
    value = _read_settings(path).get("stage2_wait_seconds", 10)
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 300:
        return value
    return 10


def save_stage2_wait_seconds(value, path=SETTINGS_PATH):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 300:
        raise ValueError("Aşama-2 bekleme süresi 0–300 saniye olmalı.")
    data = _read_settings(path)
    data["stage2_wait_seconds"] = value
    _write_settings(path, data)


def load_stage2_field(path=SETTINGS_PATH, fallback=(105.0, 120.0, 150.0, 165.0)):
    value = _read_settings(path).get("stage2_field")
    if (_valid_stage2_field(value)
            and abs(value[0] - fallback[0]) <= 0.001
            and abs(value[3] - fallback[3]) <= 0.001):
        return tuple(float(item) for item in value)
    return tuple(float(item) for item in fallback)


def save_stage2_field(points, search_settings, path=SETTINGS_PATH):
    if not _valid_stage2_field(points):
        raise ValueError("SAHA açıları soldan sağa artmalı ve toplam en az 10° olmalı.")
    search_settings.validate()
    if (abs(points[0] - search_settings.az_min_deg) > 0.001
            or abs(points[3] - search_settings.az_max_deg) > 0.001):
        raise ValueError("SAHA uçları tarama ayarıyla eşleşmeli.")
    data = _read_settings(path)
    data["stage2_field"] = [float(item) for item in points]
    data["search"] = search_settings.to_dict()
    data.pop("stage2_reference", None)
    _write_settings(path, data)


def _valid_stage2_field(value):
    return (
        isinstance(value, (list, tuple))
        and len(value) == 4
        and all(isinstance(item, (int, float)) and not isinstance(item, bool)
                for item in value)
        and 0.0 <= value[0] < value[1] < value[2] < value[3] <= 270.0
        and value[3] - value[0] >= 10.0
    )

