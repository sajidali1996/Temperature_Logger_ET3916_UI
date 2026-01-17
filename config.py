from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Any, Dict, List


def _default_settings_path() -> Path:
    """
    Store settings in a per-user location.
    Windows: %APPDATA%/TemperatureLoggerET3916/settings.json
    Others:  ~/.temperature_logger_et3916/settings.json
    """
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata) / "TemperatureLoggerET3916"
    else:
        base = Path.home() / ".temperature_logger_et3916"
    base.mkdir(parents=True, exist_ok=True)
    return base / "settings.json"


@dataclass
class AppSettings:
    # UI preferences
    output_dir: str = ""
    channel_count: int = 8
    interval_s: float = 2.0
    max_points: int = 300

    # Remembered channel names (always length 64; UI uses first N)
    channel_names: List[str] = field(default_factory=lambda: [f"CH{i:02d}" for i in range(1, 65)])


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or _default_settings_path()

    def load(self) -> AppSettings:
        if not self.path.exists():
            return AppSettings()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            s = AppSettings()
            self._apply_dict(s, data)
            # sanitize channel_names length
            if not isinstance(s.channel_names, list):
                s.channel_names = [f"CH{i:02d}" for i in range(1, 65)]
            if len(s.channel_names) < 64:
                s.channel_names += [f"CH{i:02d}" for i in range(len(s.channel_names) + 1, 65)]
            if len(s.channel_names) > 64:
                s.channel_names = s.channel_names[:64]
            return s
        except Exception:
            # If settings got corrupted, fall back safely
            return AppSettings()

    def save(self, settings: AppSettings) -> None:
        data = asdict(settings)
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def _apply_dict(self, settings: AppSettings, data: Dict[str, Any]) -> None:
        # Allow forward compatibility: ignore unknown keys
        if "output_dir" in data and isinstance(data["output_dir"], str):
            settings.output_dir = data["output_dir"]
        if "channel_count" in data:
            try:
                cc = int(data["channel_count"])
                if 1 <= cc <= 64:
                    settings.channel_count = cc
            except Exception:
                pass
        if "interval_s" in data:
            try:
                iv = float(data["interval_s"])
                if iv > 0:
                    settings.interval_s = iv
            except Exception:
                pass
        if "max_points" in data:
            try:
                mp = int(data["max_points"])
                if mp > 10:
                    settings.max_points = mp
            except Exception:
                pass
        if "channel_names" in data and isinstance(data["channel_names"], list):
            # keep only strings
            cleaned = []
            for x in data["channel_names"]:
                cleaned.append(str(x) if x is not None else "")
            settings.channel_names = cleaned
