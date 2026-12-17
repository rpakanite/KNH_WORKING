#!/usr/bin/env python3
"""자동 후보 검토 도우미.

  python3 review.py show 후보.json
      학생(문구)별로 원문과 후보 목록을 번호와 함께 출력한다.

  python3 review.py apply 후보.json 검토.json 검토완료.json
      검토.json의 결정을 반영한다. 형식(키는 show에 나온 문구 번호 #0, #1 …):
      {
        "#0": {
          "confirm": [0, 3],            # 문맥 확인 후 맞는 후보(check=true) 번호
          "drop": [5],                  # 오탐이라 지울 후보 번호(확정 후보도 지울 수 있음)
          "edit": {"3": {"reason": "...", "fix": "..."}},   # 후보 내용 고치기
          "add": [                      # Claude가 원문을 읽고 직접 찾은 것
            {"cat": "맞춤법", "match": "틀린말", "nth": 1, "reason": "...", "fix": "바른말"},
            {"cat": "기재요령", "match": "...", "reason": "...", "ref": "02_유의사항 p18"}
          ]
        }
      }
      검토.json에 언급되지 않은 check=true 후보는 표시되지 않는다(확인하지 않은 후보는 버림).
"""
import json
import sys
from pathlib import Path


def show(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    for i, r in enumerate(d["records"]):
        print(f"\n#{i} [{r['반']}반 {r['번호']} {r['이름']} / {r['영역']}] {r['chars']}자 {r['bytes']}B"
              f" 한도 {r['limit']}자 · 최고 유사도 {r.get('sim_max', 0) * 100:.1f}%")
        print("   " + r["text"].replace("\n", "\n   "))
        for k, f in enumerate(r["findings"]):
            seg = " / ".join(r["text"][a:b] for a, b in f.get("ranges", []))[:60]
            mark = "?" if f.get("check") else "!"
            fix = f" → {f['fix']}" if f.get("fix") is not None else ""
            print(f"   {k:>2}{mark} {f['cat']:<5} 「{seg}」{fix} :: {f['reason'][:60]}")


def apply(cand, rev, out):
    d = json.loads(Path(cand).read_text(encoding="utf-8"))
    rv = json.loads(Path(rev).read_text(encoding="utf-8"))
    for i, r in enumerate(d["records"]):
        dec = rv.get(f"#{i}", {})
        conf, drop = set(dec.get("confirm", [])), set(dec.get("drop", []))
        # confirm_match: [["분류", "표시된 글자"], ...] — 번호 대신 분류와 글자로 후보를 확정
        for item in dec.get("confirm_match", []):
            cat, seg = item[0], item[1]
            hit = [k for k, f in enumerate(r["findings"]) if f["cat"] == cat
                   and seg in " / ".join(r["text"][a:b] for a, b in f.get("ranges", []))]
            if not hit:
                sys.exit(f"#{i}: 확정할 후보 없음 {cat} '{seg}'")
            conf |= set(hit)
            if len(item) > 2:  # [분류, 글자, {바꿀 내용}]
                for k in hit:
                    r["findings"][k].update(item[2])
        for cat, seg in dec.get("drop_match", []):
            drop |= {k for k, f in enumerate(r["findings"]) if f["cat"] == cat
                     and seg in " / ".join(r["text"][a:b] for a, b in f.get("ranges", []))}
        for k, f in enumerate(r["findings"]):
            if k in conf:
                f["confirmed"] = True
            if k in drop:
                f["drop"] = True
            if str(k) in dec.get("edit", {}):
                f.update(dec["edit"][str(k)])
        for f in dec.get("add", []):
            if f["match"] not in r["text"]:
                sys.exit(f"#{i}: 원문에 '{f['match']}' 없음")
            r["findings"].append(dict(f, reviewed=True))
    d["meta"]["reviewed"] = True
    Path(out).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: {out}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["show"]:
        show(a[1])
    elif a[:1] == ["apply"]:
        apply(a[1], a[2], a[3])
    else:
        print(__doc__)
