import os
import yaml

from paths import BASE_DIR

_CONFIG_PATH = os.getenv("CONFIG_PATH", str(BASE_DIR / "config.yaml"))


def _load():
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    # Allow any key to be overridden by an env var: CONFIG_<KEY_UPPER>
    for key in list(data.keys()):
        env_key = f"CONFIG_{key.upper()}"
        if env_key in os.environ:
            raw = os.environ[env_key]
            original = data[key]
            if isinstance(original, bool):
                data[key] = raw.lower() in ("1", "true", "yes")
            elif isinstance(original, int):
                data[key] = int(raw)
            elif isinstance(original, float):
                data[key] = float(raw)
            else:
                data[key] = raw
    return data


_settings = _load()


def get(key, default=None):
    return _settings.get(key, default)
