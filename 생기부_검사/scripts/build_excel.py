#!/usr/bin/env python3
"""검토가 끝난 findings JSON → 색 표시 엑셀(.xlsx).

사용법:
    python3 build_excel.py 검토완료.json 결과.xlsx

findings 항목 규칙
  - cat    : 기재요령 | 맞춤법 | 띄어쓰기 | 유사도 | 서술어추천 | 관점추천
  - ranges : [[시작, 끝], ...] (원문 글자 위치, 끝은 포함 안 함)  또는
    match  : 원문에서 찾을 문자열, nth(1부터, 기본 1)로 몇 번째인지 지정
  - reason : 사유, fix : 바꿀 말(있으면), ref : 기재요령 근거(파일·쪽)
  - check=true(문맥 확인이 필요한 자동 후보)는 confirmed=true일 때만 표시
  - drop=true 이면 표시하지 않음

색 표시 규칙
  - 한 글자에 여러 영역이 겹치면 글자색은 우선순위가 가장 높은 영역 색,
    나머지 영역은 그 범위를 해당 색의 【 】 괄호로 감싸 표시한다.
  - 각 표시 뒤에 같은 색 번호(①②…)를 붙여 사유 칸과 연결한다.
"""
import json
import re
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

CATS = {  # 이름: (표시 이름, 글자색, 연한 바탕색, 구분, 우선순위)
    "기재요령": ("기재요령 위반", "FF0000", "FDE2E2", "수정 필요", 1),
    "맞춤법": ("맞춤법", "0070C0", "DDEBF7", "수정 필요", 2),
    "띄어쓰기": ("띄어쓰기", "ED7D31", "FCE4D6", "수정 필요", 3),
    "유사도": ("유사도 25% 초과", "7030A0", "E9DDF3", "수정 필요", 4),
    "서술어추천": ("관찰 불가 서술어", "00A050", "E2F0D9", "수정 추천", 5),
    "관점추천": ("교사 관점 아님", "996633", "EFE6DC", "수정 추천", 6),
}
NUMS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑㉒㉓㉔㉕㉖㉗㉘㉙㉚㉛㉜㉝㉞㉟㊱㊲㊳㊴㊵㊶㊷㊸㊹㊺㊻㊼㊽㊾㊿"
FONT = "맑은 고딕"
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def num(i):
    return NUMS[i] if i < len(NUMS) else f"({i + 1})"


def resolve(text, f):
    if "ranges" in f and f["ranges"]:
        return [tuple(r) for r in f["ranges"]]
    m, nth = f["match"], f.get("nth", 1)
    pos = -1
    for _ in range(nth):
        pos = text.find(m, pos + 1)
        if pos < 0:
            raise ValueError(f"원문에서 '{m}'({nth}번째)을 찾지 못함: {text[:30]}…")
    return [(pos, pos + len(m))]


def active(f):
    if f.get("drop"):
        return False
    if f.get("check") and not f.get("confirmed"):
        return False
    return True


def prepare(rec):
    text = rec["text"]
    fs = [dict(f) for f in rec.get("findings", []) if active(f)]
    for f in fs:
        f["_r"] = resolve(text, f)
        f["_p"] = CATS[f["cat"]][4]
    # 표시 순서: 시작 위치 → 우선순위
    fs.sort(key=lambda f: (min(r[0] for r in f["_r"]), f["_p"]))
    for i, f in enumerate(fs):
        f["_n"] = i
    return text, fs


def rich_text(text, fs):
    """글자색 + 겹침 괄호 + 번호 표식을 가진 CellRichText 생성."""
    L = len(text)
    cover = [[] for _ in range(L)]  # 글자별 덮는 finding 목록
    for f in fs:
        if f.get("whole"):
            continue  # 글자 수 초과처럼 전체에 걸린 것은 사유 칸에만
        for s, e in f["_r"]:
            for k in range(max(0, s), min(L, e)):
                cover[k].append(f)
    # 겹치는지 판단: 범위 안에 자기보다 우선순위가 높은(같으면 먼저 나온) 다른 finding이 있으면 괄호 표시
    def outranks(a, b):
        return (a["_p"], a["_n"]) < (b["_p"], b["_n"])
    # 괄호 여부는 범위(구간)마다 판단: 구간 안에 더 높은 우선순위 표시가 겹치면 괄호
    opens, closes, bracket = {}, {}, set()
    for f in fs:
        if f.get("whole"):
            continue
        for s, e in f["_r"]:
            br = any(g is not f and outranks(g, f) for k in range(max(0, s), min(L, e)) for g in cover[k])
            if br:
                bracket.add((id(f), e))
                opens.setdefault(s, []).append(f)
            closes.setdefault(e, []).append(f)

    blocks = []

    def add(t, color=None, bold=False, underline=None, italic=False, sz=10):
        if not t:
            return
        font = InlineFont(rFont=FONT, sz=sz, color=color or "000000", b=bold, u=underline, i=italic)
        if blocks and blocks[-1].font == font:
            blocks[-1] = TextBlock(font, blocks[-1].text + t)
        else:
            blocks.append(TextBlock(font, t))

    def style_of(f):
        rec = CATS[f["cat"]][3] == "수정 추천"
        return dict(color=CATS[f["cat"]][1], bold=True,
                    underline=None if rec else "single", italic=rec)

    for k in range(L + 1):
        # 닫는 표식(괄호·번호): 우선순위 낮은 것부터 안쪽
        for f in sorted(closes.get(k, []), key=lambda f: -f["_p"]):
            st = style_of(f)
            if (id(f), k) in bracket:
                add("】", st["color"], True)
            add(num(f["_n"]), st["color"], True, sz=8)
        if k == L:
            break
        for f in sorted(opens.get(k, []), key=lambda f: f["_p"]):
            add("【", CATS[f["cat"]][1], True)
        if cover[k]:
            top = min(cover[k], key=lambda g: (g["_p"], g["_n"]))
            add(text[k], **style_of(top))
        else:
            add(text[k])
    return CellRichText(blocks)


def reasons_rich(fs, kinds):
    blocks = []
    for f in fs:
        if CATS[f["cat"]][3] not in kinds:
            continue
        name, color = CATS[f["cat"]][0], CATS[f["cat"]][1]
        head = f"{num(f['_n'])} [{name}] "
        blocks.append(TextBlock(InlineFont(rFont=FONT, sz=10, color=color, b=True), head))
        body = f["reason"]
        if f.get("fix") is not None:
            body += f" → '{f['fix']}'" if f["fix"] else " → 삭제"
        if f.get("ref"):
            body += f" (근거: {f['ref']})"
        blocks.append(TextBlock(InlineFont(rFont=FONT, sz=10, color="000000"), body + "\n"))
    if not blocks:
        return ""
    last = blocks[-1]
    blocks[-1] = TextBlock(last.font, last.text.rstrip("\n"))
    return CellRichText(blocks)


def corrected(text, fs):
    """수정 필요 항목 중 fix가 있는 것만 반영한 문장(겹치면 우선순위 높은 것만)."""
    edits = []
    for f in sorted(fs, key=lambda f: f["_p"]):
        if CATS[f["cat"]][3] != "수정 필요" or f.get("fix") is None or len(f["_r"]) != 1:
            continue
        s, e = f["_r"][0]
        if any(not (e <= a or s >= b) for a, b, _ in edits):
            continue
        edits.append((s, e, f["fix"]))
    out = text
    for s, e, t in sorted(edits, reverse=True):
        out = out[:s] + t + out[e:]
    out = re.sub(r" {2,}", " ", out).replace(" .", ".").strip()
    return out if edits else ""


def neis_bytes(s):
    return sum(1 if ord(c) < 128 else 3 for c in s)


SHEET_ORDER = ["교과 세특", "자율활동", "동아리활동", "진로활동", "행동특성 및 종합의견", "행특(과년도)",
               "봉사활동", "독서활동", "출결"]
HEADS = ["반", "번호", "이름", "영역", "원문 (색 표시)", "글자 수 / Byte (한도)", "같은 반 최고 유사도",
         "수정 필요 사유", "수정 추천 (서술어·관점)", "수정 필요 반영 문장 (참고)"]
WIDTHS = [5, 8, 9, 12, 70, 14, 11, 60, 50, 60]


def sheet_of(rec):
    """레코드가 들어갈 시트(영역) 이름."""
    kind, area = rec.get("kind", ""), rec.get("영역", "") or ""
    if kind == "세특" or area.startswith("세특"):
        return "교과 세특"
    if kind.startswith("창체") or area.startswith(("자율", "동아리", "진로")):
        for a in ("자율활동", "동아리활동", "진로활동"):
            if a in area:
                return a
        return "창의적 체험활동"
    if kind == "행특" or area.startswith("행특") or "행동특성" in area:
        return "행특(과년도)" if "과년도" in area else "행동특성 및 종합의견"
    if kind == "봉사" or area.startswith("봉사"):
        return "봉사활동"
    if kind == "독서" or area.startswith("독서"):
        return "독서활동"
    if kind == "출결" or area.startswith("출결"):
        return "출결"
    return area.split("|")[0].split("(")[0].strip() or "기타"


def sort_key(rec, i):
    if rec.get("kind") == "세특":
        return (rec.get("과목", ""), rec.get("학기", ""), i)
    return (i,)


def safe_title(name):
    return re.sub(r"[\\/?*\[\]:]", "·", name)[:31]


def write_sheet(ws, recs, th):
    """한 영역의 검사 결과를 시트에 쓰고 [글 수, 수정 필요 글 수, 분류별 건수]를 돌려준다."""
    hdr_fill = PatternFill("solid", fgColor="404040")
    for c, (h, w) in enumerate(zip(HEADS, WIDTHS), 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
        cell.fill = hdr_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADS))}{len(recs) + 1}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    counts = {k: 0 for k in CATS}
    flagged = 0
    for i, rec in enumerate(recs, 2):
        text, fs = prepare(rec)
        for f in fs:
            counts[f["cat"]] += 1
        lim = rec.get("limit")
        b = rec.get("bytes", neis_bytes(text))
        vals = [rec.get("반", ""), rec.get("번호", ""), rec.get("이름", ""), rec.get("영역", ""),
                rich_text(text, fs) if fs else text,
                f"{len(text)}자 / {b}B" + (f"\n(한도 {lim}자·{lim * 3}B)" if lim else ""),
                "비교 제외" if rec.get("nosim") else f"{rec.get('sim_max', 0) * 100:.1f}%",
                reasons_rich(fs, {"수정 필요"}), reasons_rich(fs, {"수정 추천"}), corrected(text, fs)]
        for c, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=c, value=v)
            cell.alignment = Alignment(vertical="top", wrap_text=True,
                                       horizontal="center" if c in (1, 2, 3, 4, 6, 7) else "left")
            cell.border = BORDER
            if not isinstance(v, CellRichText):
                cell.font = Font(name=FONT, size=10)
        if lim and b > lim * 3:
            ws.cell(row=i, column=6).fill = PatternFill("solid", fgColor=CATS["기재요령"][2])
            ws.cell(row=i, column=6).font = Font(name=FONT, size=10, bold=True, color=CATS["기재요령"][1])
        if rec.get("sim_max", 0) > th:
            ws.cell(row=i, column=7).fill = PatternFill("solid", fgColor=CATS["유사도"][2])
            ws.cell(row=i, column=7).font = Font(name=FONT, size=10, bold=True, color=CATS["유사도"][1])
        if any(CATS[f["cat"]][3] == "수정 필요" for f in fs):
            flagged += 1
        else:
            ws.cell(row=i, column=8, value="수정 필요 사항 없음").font = Font(name=FONT, size=10, color="808080")
        lines = max(len(text) // 45 + 1, sum(1 for f in fs) + 1)
        ws.row_dimensions[i].height = min(409, 15 * lines + 6)
    return [len(recs), flagged, counts]


def write_summary(ws, rows):
    heads = ["영역(시트)", "글 수", "수정 필요 글 수"] + [CATS[k][0] for k in CATS]
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    for c, h in enumerate(heads, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
        cell.fill = PatternFill("solid", fgColor="404040")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = 22 if c == 1 else 12
    for r, (name, (n, flagged, counts)) in enumerate(rows, 2):
        vals = [name, n, flagged] + [counts[k] for k in CATS]
        for c, v in enumerate(vals, 1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="left" if c == 1 else "center")
            color = CATS[list(CATS)[c - 4]][1] if c >= 4 and v else "000000"
            cell.font = Font(name=FONT, size=10, bold=bool(c >= 4 and v), color=color)
        ws.cell(row=r, column=1).hyperlink = f"#'{name}'!A1"
    note = ws.cell(row=len(rows) + 3, column=1,
                   value="분류별 숫자는 표시된 곳(건) 수, 유사도는 다른 학생과 겹친 구간 수. 영역 이름을 누르면 해당 시트로 이동.")
    note.font = Font(name=FONT, size=9, color="808080")


def main():
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    data = json.loads(src.read_text(encoding="utf-8"))
    recs = data["records"]
    wb = Workbook()

    th = data.get("meta", {}).get("threshold", 0.25)
    hdr_fill = PatternFill("solid", fgColor="404040")

    # ---- 영역별 검사 결과 시트 ----
    groups = {}
    for idx, rec in enumerate(recs):
        groups.setdefault(sheet_of(rec), []).append(idx)
    names = sorted(groups, key=lambda n: (SHEET_ORDER.index(n) if n in SHEET_ORDER else len(SHEET_ORDER), n))
    summary = []
    wb.remove(wb.active)
    sm_ws = wb.create_sheet("요약")
    for name in names:
        ws = wb.create_sheet(safe_title(name))
        idxs = sorted(groups[name], key=lambda i: sort_key(recs[i], i))
        summary.append((ws.title, write_sheet(ws, [recs[i] for i in idxs], th)))
    write_summary(sm_ws, summary)

    # ---- 범례 ----
    lg = wb.create_sheet("범례")
    lg.column_dimensions["A"].width = 22
    lg.column_dimensions["B"].width = 12
    lg.column_dimensions["C"].width = 90
    rows = [("영역", "구분", "설명")]
    desc = {
        "기재요령": "2026학년도 학교생활기록부 기재요령(중학교) 위반: 기재 금지 사항, 글자 수 초과, 명사형 종결, 특수문자·영문 등",
        "맞춤법": "한글 맞춤법·표준어 규정에 어긋난 표기",
        "띄어쓰기": "한글 맞춤법 띄어쓰기 규정에 어긋난 부분",
        "유사도": f"같은 반·같은 영역 학생 글과 공백·문장부호를 뺀 {data.get('meta', {}).get('ngram', 6)}글자 연속 일치 구간이 전체의 {th * 100:.0f}%를 넘음(보라색이 겹친 구간)",
        "서술어추천": "교사가 직접 관찰할 수 없는 내면 상태 서술어(느낌·깨달음·생각 등) — 수정 추천",
        "관점추천": "학생의 관점(1인칭, 학생 글 문체, 자기 진술 의존)으로 쓴 문장 — 수정 추천",
    }
    for k, v in CATS.items():
        rows.append((v[0], v[3], desc[k]))
    for r, row in enumerate(rows, 1):
        for c, val in enumerate(row, 1):
            cell = lg.cell(row=r, column=c, value=val)
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.font = Font(name=FONT, size=10, bold=(r == 1 or c == 1))
            if r == 1:
                cell.fill = hdr_fill
                cell.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        if r > 1:
            k = list(CATS)[r - 2]
            lg.cell(row=r, column=1).font = Font(name=FONT, size=10, bold=True, color=CATS[k][1],
                                                 underline=None if CATS[k][3] == "수정 추천" else "single",
                                                 italic=CATS[k][3] == "수정 추천")
            lg.cell(row=r, column=1).fill = PatternFill("solid", fgColor=CATS[k][2])
    note_row = len(rows) + 2
    notes = [
        "읽는 법",
        "• 수정 필요 = 굵은 글씨+밑줄, 수정 추천 = 굵은 글씨+기울임.",
        "• 한 부분에 여러 영역이 겹치면 글자색은 위 표에서 위쪽(우선순위 높은) 영역 색이고, 나머지 영역은 그 범위를 자기 색 【 】 괄호로 감쌈.",
        "• 각 표시 끝의 같은 색 번호(①②…)가 '수정 필요 사유'·'수정 추천' 칸의 번호와 연결됨.",
        "• 글자 수: 교육정보시스템 기준 한글 3Byte, 영문·숫자·기호·엔터 1Byte. 한도는 기재요령 [참고7] p162(학년 단위).",
        "• '수정 필요 반영 문장'은 바꿀 말이 정해진 수정 필요 항목만 반영한 참고용 문장이며, 기재 금지 내용 삭제나 유사도 해소는 교사가 직접 다시 써야 함.",
        "• 자동 검사 후보는 모두 사람이 문맥을 다시 확인한 것만 표시함(기재요령은 원문 쪽수를 근거로 적음).",
    ]
    for j, t in enumerate(notes):
        cell = lg.cell(row=note_row + j, column=1, value=t)
        cell.font = Font(name=FONT, size=10, bold=(j == 0))
        lg.merge_cells(start_row=note_row + j, start_column=1, end_row=note_row + j, end_column=3)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        lg.row_dimensions[note_row + j].height = 30 if j else 18

    # ---- 유사도 표 ----
    sm = wb.create_sheet("유사도")
    groups = {}
    for m in data.get("similarity", []):
        groups.setdefault((m["반"], m["영역"]), []).append(m)
    r = 1
    for (ban, area), ms in groups.items():
        members = sorted({m["from"] for m in ms} | {m["to"] for m in ms})
        label = lambda i: " ".join(x for x in (recs[i].get("번호", ""), recs[i].get("이름", "")) if x) or f"#{i + 1}"
        area_label = area.split("|", 1)[1].replace("|", " ") if "|" in area else area
        t = sm.cell(row=r, column=1, value=f"{ban}반 · {area_label or '영역 미지정'}  (행 학생의 글이 열 학생의 글과 겹치는 비율)")
        t.font = Font(name=FONT, size=11, bold=True)
        r += 1
        for c, i in enumerate(members, 2):
            cell = sm.cell(row=r, column=c, value=label(i))
            cell.font = Font(name=FONT, size=9, bold=True)
            cell.alignment = Alignment(horizontal="center", wrap_text=True)
            cell.border = BORDER
            sm.column_dimensions[get_column_letter(c)].width = 10
        sm.column_dimensions["A"].width = 14
        look = {(m["from"], m["to"]): m["ratio"] for m in ms}
        for i in members:
            r += 1
            h = sm.cell(row=r, column=1, value=label(i))
            h.font = Font(name=FONT, size=9, bold=True)
            h.border = BORDER
            for c, j in enumerate(members, 2):
                cell = sm.cell(row=r, column=c)
                cell.border = BORDER
                cell.alignment = Alignment(horizontal="center")
                if i == j:
                    cell.fill = PatternFill("solid", fgColor="D9D9D9")
                    continue
                v = look.get((i, j), 0)
                cell.value = v
                cell.number_format = "0.0%"
                over = v > th
                cell.font = Font(name=FONT, size=9, bold=over, color=CATS["유사도"][1] if over else "000000")
                if over:
                    cell.fill = PatternFill("solid", fgColor=CATS["유사도"][2])
        r += 2
    if r == 1:
        sm.cell(row=1, column=1, value="같은 반·같은 영역으로 비교할 학생이 2명 이상인 묶음이 없음").font = Font(name=FONT, size=10)

    wb.save(dst)
    print(f"저장: {dst}")


if __name__ == "__main__":
    main()
