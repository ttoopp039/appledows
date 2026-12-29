"""Per-user terminal transfers only. No engine keys, commands or network state."""
import json
import math
from pathlib import Path


def save(path, jobs, final):
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{k: row[k] for k in ("created", "protocol", "name", "summary", "incoming",
                                     "phase", "reason", "paths", "done", "total")}
            for row in jobs.values() if row["phase"] in final]
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(rows[-100:], ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def read(path, final, token):
    if not path.exists():
        return {}
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError
    result = {}
    for item in rows[-100:]:
        if (not isinstance(item, dict) or item.get("phase") not in final
                or item.get("protocol") not in ("localsend", "airdrop")
                or not all(isinstance(item.get(k), str) for k in ("name", "summary", "reason"))
                or type(item.get("incoming")) is not bool or not math.isfinite(item["created"])
                or not 0 < item["created"] < 1e11 or not isinstance(item["paths"], list)
                or not all(isinstance(p, str) and Path(p).is_absolute()
                           and not p.startswith("\\") and "\x00" not in p for p in item["paths"])
                or any(type(item[k]) is not int or not 0 <= item[k] < 2**63
                       for k in ("done", "total") if item[k] is not None)):
            continue
        key = token()
        result[key] = dict(key=key, can_cancel=False, **{k: item[k] for k in (
            "created", "protocol", "name", "summary", "incoming", "phase", "reason",
            "paths", "done", "total")})
    return result
