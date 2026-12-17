#!/usr/bin/env python3
"""검토 결정 누적 도우미: 표준입력의 JSON({"#번호": {...}})을 검토.json에 합친다(add는 이어 붙이고 confirm·drop은 합집합)."""
import json
import sys
from pathlib import Path

p = Path(sys.argv[1])
cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
new = json.loads(sys.stdin.read())
for k, v in new.items():
    c = cur.setdefault(k, {})
    for key in ("confirm", "drop"):
        if key in v:
            c[key] = sorted(set(c.get(key, [])) | set(v[key]))
    for key in ("confirm_match", "drop_match"):
        if key in v:
            c.setdefault(key, []).extend(v[key])
    if "add" in v:
        c.setdefault("add", []).extend(v["add"])
    if "edit" in v:
        c.setdefault("edit", {}).update(v["edit"])
p.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(new)}건 반영, 누적 {len(cur)}건")
