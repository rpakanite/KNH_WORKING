#!/usr/bin/env python3
"""나이스(교육정보시스템) 학교생활기록부 출력 엑셀 → 검사용 레코드 JSON.

사용법:
    python3 parse_neis.py 출력.json 파일1.xlsx [파일2.xlsx ...]

- 파일 제목 줄('학교생활기록부 ○○')로 종류를 알아내고, 머리글 줄의 열 위치를 읽는다.
- 쪽이 넘어가며 잘린 문장(번호·이름 없이 본문 칸만 있는 줄)은 앞 레코드에 이어 붙인다.
  이어 붙인 위치는 레코드의 joins에 남긴다(띄어쓰기 판단 시 확인용).
- 인적사항(주소·주민등록번호)은 읽지 않는다. 서술형 칸이 없는 학적사항도 건너뛴다.
"""
import json
import re
import sys
import warnings
from pathlib import Path

import openpyxl

warnings.filterwarnings("ignore")
try:
    from kiwipiepy import Kiwi
    KIWI = Kiwi()
except Exception:  # 형태소 분석기가 없으면 이음 위치에 공백을 넣지 않음
    KIWI = None


def s(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def load(path):
    ws = openpyxl.load_workbook(path, data_only=True).active
    return [list(r) for r in ws.iter_rows(values_only=True)]


def find_cols(row, names):
    out = {}
    for j, c in enumerate(row):
        t = re.sub(r"\s+", "", s(c))
        for key, pats in names.items():
            if key not in out and any(t == p or t.startswith(p) for p in pats):
                out[key] = j
    return out


def is_noise(vals):
    """쪽 번호 줄, 출력일, 반 표시, 사용자명 줄."""
    joined = " ".join(vals)
    return (not vals or "/" in vals and "인천" in joined or re.fullmatch(r"\d{4}\.\d{2}\.\d{2}\.", joined)
            or "사용자명" in joined or "학교생활기록부" in joined
            or re.fullmatch(r"\d학년\s*\d+반", joined))


def nonempty(row):
    return [(j, s(c)) for j, c in enumerate(row) if s(c)]


def join_sep(a, b):
    """쪽 넘김으로 잘린 두 조각 사이에 공백이 있었는지 추정한다(원문 공백은 출력 때 사라짐)."""
    if not a or not b or a[-1].isspace() or b[0].isspace():
        return ""
    if a[-1] in ".,)!?" or b[0] == "(":
        return " "
    if "가" <= a[-1] <= "힣" and "가" <= b[0] <= "힣" and KIWI is not None:
        left = a[-12:]
        sp = KIWI.space(left + b[:12], reset_whitespace=False)
        k = len(left.replace(" ", ""))
        cnt = 0
        for i, ch in enumerate(sp):
            if ch != " ":
                cnt += 1
            if cnt == k:
                return " " if i + 1 < len(sp) and sp[i + 1] == " " else ""
    return ""


def parse_generic(rows, kind, names, text_key, ban, extra=None, key=None):
    """번호·이름은 이어받고, 본문만 있는 줄은 이어 붙인다."""
    recs, cols, cur = [], None, {}
    area_title = kind
    for row in rows:
        ne = nonempty(row)
        vals = [v for _, v in ne]
        joined = " ".join(vals)
        m = re.search(r"학교생활기록부\s*(.+)", joined)
        if m:
            area_title = m.group(1)
            continue
        if not ne or is_noise(vals):
            continue
        hdr = find_cols(row, names)
        if len(hdr) >= 2 and len(hdr) * 3 >= len(ne):
            cols = {**(cols or {}), **hdr}
            continue
        if not cols or text_key not in cols:
            continue
        d = {k: s(row[j]) if j < len(row) else "" for k, j in cols.items()}
        only_text = all(not d[k] for k in d if k != text_key) and d[text_key]
        if key and key in d and not d[key] and d[text_key]:
            only_text = True
        if only_text and recs and recs[-1]["text"] == "희망분야":
            new = {k: v for k, v in recs[-1].items() if k != "joins"}
            new["text"] = d[text_key]
            recs.append(new)
            continue
        if only_text and recs:
            last = recs[-1]
            a, b = last["text"], d[text_key]
            sep = join_sep(a, b)
            last.setdefault("joins", []).append([len(a), len(a) + len(sep)])
            last["text"] = a + sep + b
            continue
        for k in ("번호", "이름", "과목", "학년", "학년도"):
            if k in d and d[k]:
                cur[k] = d[k]
            elif k in d:
                d[k] = cur.get(k, "")
        if d.get("번호") and d["번호"] != cur.get("_num"):
            cur["_num"] = d["번호"]
        if not d[text_key]:
            continue
        rec = {"반": ban, "번호": d.get("번호", ""), "이름": d.get("이름", ""), "kind": kind,
               "학년": d.get("학년", ""), "text": d[text_key]}
        for k in d:
            if k not in rec and k != text_key:
                rec[k] = d[k]
        if extra:
            extra(rec, area_title)
        recs.append(rec)
    return recs


def class_of(rows):
    for r in rows[:12]:
        for c in r:
            m = re.match(r"(\d)학년\s*(\d+)반", s(c))
            if m:
                return m.group(2), m.group(1)
    return "", ""


def parse_file(path):
    rows = load(path)
    title = " ".join(s(c) for r in rows[:8] for c in r if "학교생활기록부" in s(c))
    ban, grade = class_of(rows)
    if "인적사항" in title or "학적" in title:
        return title, []
    if "세부능력" in title:
        names = {"과목": ["과목"], "학년": ["학년"], "학기": ["학기"], "번호": ["번호"], "이름": ["성명"],
                 "text": ["세부능력및특기사항"]}
        recs = parse_generic(rows, "세특", names, "text", ban, key="학기")
        for r in recs:
            r["영역"] = f"세특-{r['과목']}"
    elif "행동특성" in title:
        names = {"번호": ["번호"], "이름": ["성명"], "학년": ["학년"], "text": ["행동특성및종합의견"]}
        recs = parse_generic(rows, "행특", names, "text", ban, key="학년")
        for r in recs:
            r["영역"] = "행특"
    elif "창의적" in title:
        names = {"번호": ["번호"], "이름": ["성명"], "학년": ["학년"], "영역명": ["영역"], "시간": ["시간"],
                 "text": ["특기사항"]}

        def ex(rec, area_title):
            m = re.search(r"\((.+?)\)", area_title)
            rec["영역"] = m.group(1) if m else rec.get("영역명", "창체")
        recs = parse_generic(rows, "창체", names, "text", ban, ex, key="영역명")
        # 진로활동: '희망분야' 줄은 본문이 아니라 희망 분야 값 → 다음 줄 본문과 분리
        merged = []
        for r in recs:
            if r["text"] == "희망분야" or r["text"].startswith("희망분야"):
                r["kind"] = "창체-희망분야"
                r["영역"] = "진로활동(희망분야)"
                r["text"] = ""
            merged.append(r)
        recs = merged
    elif "봉사" in title:
        names = {"번호": ["번호"], "이름": ["성명"], "학년": ["학년"], "일자": ["일자또는기간"],
                 "장소": ["장소또는주관기관명"], "text": ["활동내용"], "시간": ["시간"]}
        recs = parse_generic(rows, "봉사", names, "text", ban, key="일자")
        for r in recs:
            r["영역"] = "봉사활동실적 활동내용"
    elif "독서" in title:
        names = {"번호": ["번호"], "이름": ["성명"], "과목": ["과목또는영역"], "학년도": ["학년도"], "학년": ["학년"],
                 "학기": ["학기"], "text": ["독서활동상황"]}
        recs = parse_generic(rows, "독서", names, "text", ban, key="학기")
        for r in recs:
            r["영역"] = "독서-공통" if r.get("과목") == "공통" else f"독서-과목별({r.get('과목', '')})"
    elif "출결" in title:
        names = {"번호": ["번호"], "이름": ["성명"], "학년": ["학년"], "text": ["특기사항"]}
        recs = parse_generic(rows, "출결", names, "text", ban)
        for r in recs:
            r["영역"] = "출결 특기사항"
    else:
        recs = []
    return title, recs


def fix_hope(path, recs):
    """진로활동 '희망분야' 값을 원본에서 다시 읽어 넣는다(본문 칸이 아닌 열에 있음)."""
    rows = load(path)
    hopes = []
    for row in rows:
        ne = nonempty(row)
        if any(v == "희망분야" for _, v in ne):
            j = [j for j, v in ne if v == "희망분야"][0]
            rest = [v for k, v in ne if k > j]
            hopes.append(rest[0] if rest else "")
    it = iter(hopes)
    for r in recs:
        if r.get("kind") == "창체-희망분야":
            r["text"] = next(it, "")


def main():
    out, files = Path(sys.argv[1]), sys.argv[2:]
    allrecs, report = [], []
    for f in files:
        title, recs = parse_file(f)
        if "창의적" in title:
            fix_hope(f, recs)
        recs = [r for r in recs if r["text"]]
        # 쪽이 바뀌며 번호·이름·영역이 다시 찍힌 줄은 같은 레코드의 이어지는 부분
        merged = []
        for r in recs:
            ident = (r["kind"], r["번호"], r.get("영역"), r.get("학기"), r.get("학년"), r.get("과목"))
            if merged and r["kind"] in ("세특", "창체", "행특") and merged[-1]["_id"] == ident:
                last = merged[-1]
                a, b = last["text"], r["text"]
                sep = join_sep(a, b)
                last.setdefault("joins", []).append([len(a), len(a) + len(sep)])
                last["text"] = a + sep + b
                continue
            r["_id"] = ident
            merged.append(r)
        for r in merged:
            r.pop("_id", None)
        recs = merged
        report.append((Path(f).name, title, len(recs)))
        for r in recs:
            r["file"] = Path(f).name
        allrecs += recs
    out.write_text(json.dumps(allrecs, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, title, n in report:
        print(f"{name}: [{title}] {n}건")


if __name__ == "__main__":
    main()
