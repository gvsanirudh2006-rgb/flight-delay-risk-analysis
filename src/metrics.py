"""Read and write outputs/metrics.json, the single source of every reported number."""
import json

import numpy as np

from src import config


def _plain(value):
    """Turn numpy and pandas values into plain JSON types."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return None if np.isnan(value) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def load() -> dict:
    """Return all saved metrics (empty if none yet)."""
    if config.METRICS_JSON.exists():
        return json.loads(config.METRICS_JSON.read_text(encoding="utf-8"))
    return {}


def update(section: str, values: dict) -> None:
    """Replace one section of metrics.json, keeping the other sections."""
    config.OUTPUTS.mkdir(parents=True, exist_ok=True)
    data = load()
    data[section] = _plain(values)
    config.METRICS_JSON.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
