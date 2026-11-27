# -*- coding: utf-8 -*-
"""자리 배정 엔진.

교실 격자(가로 = 열, 세로 = 행), 학생 명단, 배치 조건을 받아
조건을 모두 만족하는 자리 배치를 찾고 텍스트 / SVG / HTML 로 그려 준다.

좌표 약속
  - 행(row) 1 = 칠판·교탁과 가장 가까운 맨 앞줄, 행 번호가 커질수록 뒤쪽.
  - 열(col) 1 = 학생이 칠판을 바라볼 때 가장 왼쪽, 열 번호가 커질수록 오른쪽.
  - 분단 = 좌우로 붙어 있는 열 묶음(기본 2열씩). 남녀짝 조건에서만 쓴다.
"""

from __future__ import annotations

import itertools
import json
import random
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

# ---------------------------------------------------------------- 기본 설정 --

GRID_VALID_DAYS = 365          # 1번 질문한 격자 크기를 유지하는 기간(1년)
DEFAULT_BLOCK_WIDTH = 2        # 한 분단을 이루는 열 수
DEFAULT_GAP = 1                # "분리" 조건의 기본 간격(두 사람 사이에 비워 둘 칸 수)
DEFAULT_MIN_DISTANCE = DEFAULT_GAP + 1   # 내부 계산용 좌석 거리(체비셰프)

GENDER_ALIASES = {
    "남": "남", "남자": "남", "m": "남", "M": "남", "1": "남",
    "여": "여", "녀": "여", "여자": "여", "f": "여", "F": "여", "2": "여",
}

RULE_KINDS = ("고정", "영역", "금지", "희망", "짝꿍", "근처", "분리", "분단분리",
              "남녀짝", "빈자리", "짝제한", "무리제한", "일부짝")


class RuleError(ValueError):
    """조건 문장을 해석하지 못했을 때."""


class SeatError(RuntimeError):
    """배치를 만들 수 없을 때."""


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text)).strip()


# ------------------------------------------------------------------ 설정값 --

def default_settings() -> dict:
    return {
        "격자": None,                 # {"가로": C, "세로": R, "설정일": "YYYY-MM-DD"}
        "교실": {"창가": "왼쪽", "분단열수": DEFAULT_BLOCK_WIDTH, "빈자리": "뒤쪽",
                "보기": "교사시점"},
        "학생": [],                   # [{"번호": 1, "이름": "홍길동", "성별": "남"}]
        "조건": [],                   # 아래 parse_rule 이 만드는 dict 목록
        "조건_수정일": None,
        "최근배치": None,             # {"일시": ..., "자리": {"이름": [행, 열]}}
    }


def load_settings(path: Path) -> dict:
    base = default_settings()
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        base.update(saved)
        # 하위 키 누락 대비
        교실 = default_settings()["교실"]
        교실.update(base.get("교실") or {})
        base["교실"] = 교실
    return base


def save_settings(path: Path, settings: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def grid_is_valid(settings: dict, today: date | None = None) -> bool:
    """격자 크기를 다시 묻지 않아도 되는지(설정 후 1년 이내인지)."""
    grid = settings.get("격자")
    if not grid or not grid.get("가로") or not grid.get("세로"):
        return False
    설정일 = grid.get("설정일")
    if not 설정일:
        return True
    today = today or date.today()
    try:
        d = datetime.strptime(설정일, "%Y-%m-%d").date()
    except ValueError:
        return True
    return (today - d).days < GRID_VALID_DAYS


def set_grid(settings: dict, 가로: int, 세로: int, today: date | None = None) -> dict:
    가로, 세로 = int(가로), int(세로)
    if 가로 < 1 or 세로 < 1:
        raise ValueError("가로·세로는 1 이상의 정수여야 합니다.")
    settings["격자"] = {
        "가로": 가로,
        "세로": 세로,
        "설정일": (today or date.today()).isoformat(),
    }
    return settings


def 추가자리(settings: dict) -> list[tuple[int, int]]:
    """격자 밖에 따로 더한 책상(예: 5행 6열). 교실.추가자리 = [[행, 열], ...]"""
    return [(int(r), int(c)) for r, c in ((settings.get("교실") or {}).get("추가자리") or [])]


def 기본세로(settings: dict) -> int:
    return int((settings.get("격자") or {})["세로"])


def grid_size(settings: dict) -> tuple[int, int]:
    """(행 수, 열 수) = (세로, 가로). 추가 책상이 더 뒤쪽 행에 있으면 그 행까지 포함한다."""
    grid = settings.get("격자") or {}
    rows = max([int(grid["세로"])] + [r for r, _ in 추가자리(settings)])
    cols = max([int(grid["가로"])] + [c for _, c in 추가자리(settings)])
    return rows, cols


def 숨김자리(settings: dict) -> set[tuple[int, int]]:
    """추가 책상 때문에 늘어난 행에서, 책상이 없는 칸(그림에 그리지 않는다)."""
    rows, cols = grid_size(settings)
    기본 = 기본세로(settings)
    extra = set(추가자리(settings))
    기본가로 = int((settings.get("격자") or {})["가로"])
    return {(r, c) for r in range(1, rows + 1) for c in range(1, cols + 1)
            if (r > 기본 or c > 기본가로) and (r, c) not in extra}


빈책상이름 = "(빈 책상)"


def 빈책상필요(settings: dict) -> bool:
    """교실.추가자리_앉힘 이 켜져 있으면, 추가 책상에도 학생을 앉히고
    대신 기존 자리 중 하나(뒷줄)를 추가로 비운다 — 가상 학생 '(빈 책상)' 으로 푼다."""
    교실 = settings.get("교실") or {}
    return bool(추가자리(settings)) and bool(교실.get("추가자리_앉힘"))


# ------------------------------------------------------------------ 명렬표 --

_NUM_PREFIX = re.compile(r"^(\d{1,3})\s*[.)\-:]?\s+(.+)$")
_GENDER_TAIL = re.compile(r"[\s/(\[·]\s*([남녀여])\s*[)\]]?$")


def parse_student(token: str, 기본번호: int) -> dict:
    tok = nfc(token)
    if not tok:
        raise RuleError("빈 이름입니다.")
    번호 = 기본번호
    m = _NUM_PREFIX.match(tok)
    if m:
        번호, tok = int(m.group(1)), m.group(2).strip()
    성별 = ""
    g = _GENDER_TAIL.search(tok)
    if g:
        성별 = GENDER_ALIASES.get(g.group(1), "")
        tok = tok[: g.start()].strip()
    if not tok:
        raise RuleError(f"이름을 찾지 못했습니다: {token!r}")
    return {"번호": 번호, "이름": tok, "성별": 성별}


def parse_students(text: str) -> list[dict]:
    """줄바꿈 / 쉼표 / 탭으로 구분된 명단 문자열을 파싱한다.

    허용 형식:  홍길동 / 홍길동(남) / 1 홍길동 남 / 1. 홍길동
    """
    학생: list[dict] = []
    for raw_line in nfc(text).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p for p in re.split(r"[,\t]", line) if p.strip()] or [line]
        for part in parts:
            학생.append(parse_student(part, len(학생) + 1))
    이름들 = [s["이름"] for s in 학생]
    중복 = {n for n in 이름들 if 이름들.count(n) > 1}
    if 중복:
        raise RuleError("이름이 중복됩니다: " + ", ".join(sorted(중복)))
    return 학생


def numbered_students(n: int) -> list[dict]:
    """이름 없이 번호만으로 명단을 만든다."""
    return [{"번호": i, "이름": f"{i}번", "성별": ""} for i in range(1, int(n) + 1)]


# -------------------------------------------------------------- 조건 해석 --

_POS_WORDS = {
    "맨앞": ("행", 1, 1), "맨 앞": ("행", 1, 1),
    "앞자리": ("행", 1, 2), "앞쪽": ("행", 1, 2), "앞": ("행", 1, 2),
    "맨뒤": ("행", -1, -1), "맨 뒤": ("행", -1, -1),
    "뒷자리": ("행", -2, -1), "뒤쪽": ("행", -2, -1), "뒤": ("행", -2, -1),
    "왼쪽": ("열", 1, 2), "좌측": ("열", 1, 2),
    "오른쪽": ("열", -2, -1), "우측": ("열", -2, -1),
    "가운데": ("열", 0, 0), "중앙": ("열", 0, 0),
}

_SEP = re.compile(r"\s*(?:,|·|/|과|와|하고|랑|이랑|-|—|~)\s*")


def _names_in(text: str, 이름들: list[str]) -> list[str]:
    """문장에서 등장하는 학생 이름을 등장 순서대로 뽑는다."""
    found: list[tuple[int, str]] = []
    for name in 이름들:
        pos = text.find(name)
        while pos != -1:
            found.append((pos, name))
            pos = text.find(name, pos + 1)
    found.sort()
    결과: list[str] = []
    for _, name in found:
        if name not in 결과:
            결과.append(name)
    return 결과


def parse_rule(line: str, 이름들: list[str]) -> dict:
    """한 줄짜리 한국어 조건 문장을 조건 dict 로 바꾼다.

    지원하는 문장 (예시)
      · 홍길동 3행 2열 고정
      · 홍길동 앞자리 / 홍길동 앞에서 2줄 이내 / 홍길동 맨뒤
      · 홍길동 왼쪽 / 홍길동 창가 / 홍길동 복도쪽
      · 홍길동 김철수 짝꿍
      · 홍길동 김철수 분리 / 홍길동 김철수 3칸 이상 떨어뜨리기
      · 홍길동 김철수 이영희 서로 다른 분단
      · 남녀 짝
      · 1행 1열 빈자리
      · {"종류": "분리", "대상들": ["홍길동", "김철수"], "최소거리": 3}   ← JSON 직접 입력
    """
    원문 = nfc(line)
    if not 원문 or 원문.startswith("#"):
        raise RuleError("빈 조건입니다.")

    if 원문.startswith("{"):
        rule = json.loads(원문)
        if rule.get("종류") not in RULE_KINDS:
            raise RuleError(f"알 수 없는 조건 종류: {rule.get('종류')!r}")
        rule.setdefault("원문", 원문)
        return rule

    text = 원문.replace(" ", "")
    대상 = _names_in(원문, 이름들)
    희망 = bool(re.search(r"(희망|원함|원한다|원해|선호|가능하면|되도록|웬만하면)", text))

    def done(rule: dict) -> dict:
        rule["원문"] = 원문
        return rule

    # 남녀 짝
    if re.search(r"남녀(짝|자리|섞)", text) or "남녀를섞" in text:
        return done({"종류": "남녀짝"})

    # 빈자리 (사람이 앉지 않는 칸)
    m = re.search(r"(\d+)행(\d+)열", text)
    if m and re.search(r"(빈자리|비움|비운다|사용안함|제외)", text):
        return done({"종류": "빈자리", "자리들": [[int(m.group(1)), int(m.group(2))]]})

    # 자리 고정
    if m and re.search(r"(고정|앉힌다|앉히기|지정|자리는)", text):
        if not 대상:
            raise RuleError("누구를 고정할지 이름을 찾지 못했습니다.")
        return done({"종류": "고정", "대상": 대상[0],
                     "행": int(m.group(1)), "열": int(m.group(2))})

    # 서로 다른 분단
    if re.search(r"다른분단|분단분리|분단을나", text) and len(대상) >= 2:
        return done({"종류": "분단분리", "대상들": 대상})

    # 붙이기 / 짝꿍
    if len(대상) >= 2 and re.search(r"(짝|붙|같이앉|나란히|옆자리|옆에)", text) \
            and not re.search(r"(안|말|금지|못)", text):
        if len(대상) > 2:
            raise RuleError("짝꿍 조건은 두 명씩만 지정할 수 있습니다: " + ", ".join(대상))
        return done({"종류": "짝꿍", "대상들": 대상[:2]})

    # 떼어놓기 / 분리
    if len(대상) >= 2 and re.search(
            r"(분리|떨어|멀리|떼|같이앉지|붙이지|옆에앉지|서로다른)", text):
        간격 = DEFAULT_GAP
        d = re.search(r"(\d+)칸", text)
        if d:
            간격 = max(0, int(d.group(1)))
        # 사이에 간격만큼 빈칸을 두려면 좌석 거리는 간격 + 1 이어야 한다
        return done({"종류": "분리", "대상들": 대상, "최소거리": 간격 + 1})

    # 앞/뒤/좌/우 영역 (금지·희망 여부 포함)
    금지 = bool(re.search(r"(금지|안됨|안돼|하지마|피함|말것|말기|제외)", text))

    def 영역종류() -> str:
        return "금지" if 금지 else ("희망" if 희망 else "영역")

    for 낱말, (축, a, b) in _POS_WORDS.items():
        key = 낱말.replace(" ", "")
        if key in text:
            if not 대상:
                raise RuleError(f"'{낱말}' 조건의 대상 학생을 찾지 못했습니다.")
            줄수 = re.search(r"(\d+)(?:줄|행|번째줄)", text)
            rule: dict = {"종류": 영역종류(), "대상": 대상[0]}
            if 축 == "행":
                if 줄수 and a > 0:
                    rule["행범위"] = [1, int(줄수.group(1))]
                elif 줄수 and a < 0:
                    rule["행범위"] = [-int(줄수.group(1)), -1]
                else:
                    rule["행범위"] = [a, b]
            else:
                rule["열범위"] = [a, b] if (a, b) != (0, 0) else "가운데"
            return done(rule)

    # 창가 / 복도 — 창가가 어느 쪽인지는 설정(교실.창가)에서 정한다
    if re.search(r"창(가|측|쪽)", text):
        if not 대상:
            raise RuleError("창가 조건의 대상 학생을 찾지 못했습니다.")
        return done({"종류": 영역종류(), "대상": 대상[0], "열범위": "창가"})
    if re.search(r"복도(쪽|측)?", text):
        if not 대상:
            raise RuleError("복도 조건의 대상 학생을 찾지 못했습니다.")
        return done({"종류": 영역종류(), "대상": 대상[0], "열범위": "복도"})

    # 'N열' · 'N행' 단독 표기 (예: 이채현 1열 희망 / 김철수 2행)
    열만 = re.search(r"(\d+)열", text)
    행만 = re.search(r"(\d+)행", text)
    if (열만 or 행만) and 대상:
        rule = {"종류": 영역종류(), "대상": 대상[0]}
        if 행만:
            rule["행범위"] = [int(행만.group(1))] * 2
        if 열만:
            rule["열범위"] = [int(열만.group(1))] * 2
        return done(rule)

    raise RuleError(f"해석하지 못한 조건입니다: {원문}")


def describe_rule(rule: dict) -> str:
    """조건 dict 를 사람이 읽을 문장으로."""
    k = rule.get("종류")
    if k == "고정":
        return f"{rule['대상']} → {rule['행']}행 {rule['열']}열 고정"
    if k in ("영역", "금지", "희망"):
        말머리 = {"금지": "금지", "희망": "희망(가능하면)"}.get(k, "배치")
        조각 = []
        if rule.get("행범위"):
            조각.append(_row_text(rule["행범위"]))
        if rule.get("열범위"):
            조각.append(_col_text(rule["열범위"]))
        if rule.get("행들"):
            조각.append("/".join(f"{n}행" for n in rule["행들"]))
        if rule.get("열들"):
            조각.append("/".join(f"{n}열" for n in rule["열들"]))
        if rule.get("자리들"):
            조각.append(" 또는 ".join(f"{r}행 {c}열" for r, c in rule["자리들"]))
        if rule.get("설명"):
            조각.append(f"({rule['설명']})")
        return f"{rule['대상']} → " + ", ".join(조각) + f" {말머리}"
    if k == "짝꿍":
        return " · ".join(rule["대상들"]) + " → 짝꿍(좌우 옆자리)"
    if k == "근처":
        return " · ".join(rule["대상들"]) + f" → {rule.get('최대거리', 1)}칸 이내"
    if k == "분리":
        간격 = int(rule.get("최소거리", DEFAULT_MIN_DISTANCE)) - 1
        설명 = "옆·앞뒤·대각선에 붙지 않게" if 간격 <= 1 else f"사이에 {간격}칸 이상 띄워"
        return " · ".join(rule["대상들"]) + f" → {설명} 떨어뜨리기(사이 {간격}칸 이상)"
    if k == "분단분리":
        return " · ".join(rule["대상들"]) + " → 서로 다른 분단"
    if k == "짝제한":
        조각 = []
        if rule.get("사람허용"):
            앞 = " · ".join(rule["사람허용"])
            뒤 = ""
            if rule.get("성별금지") or rule.get("사람금지"):
                막음 = list(rule.get("성별금지", [])) + list(rule.get("사람금지", []))
                뒤 = f", {' · '.join(막음)} 제외"
            return f"{rule['대상']} → {앞} 중에서 짝 짓기{뒤}"
        if rule.get("성별금지"):
            조각.append("/".join(rule["성별금지"]) + "학생")
        if rule.get("사람금지"):
            조각.append(" · ".join(rule["사람금지"]))
        return f"{rule['대상']} → " + ", ".join(조각) + "과(와) 짝이 되지 않게"
    if k == "무리제한":
        return (" · ".join(rule["대상들"])
                + f" → 한 번에 {rule.get('최대인원', 2)}명까지만 붙어 앉기")
    if k == "일부짝":
        영역 = []
        if rule.get("행범위"):
            영역.append(_row_text(rule["행범위"]))
        if rule.get("열범위"):
            영역.append(_col_text(rule["열범위"]))
        간격 = int(rule.get("나머지최소거리", DEFAULT_MIN_DISTANCE)) - 1
        return (" · ".join(rule["대상들"]) + f" 중 무작위 {rule.get('인원', 2)}명 → "
                + " ".join(영역) + f" 짝으로 배치, 나머지와는 사이 {간격}칸 이상")
    if k == "남녀짝":
        return "모든 짝(같은 분단 좌우)은 남녀로 구성"
    if k == "짝제한":
        조각 = []
        if rule.get("사람허용"):
            앞 = " · ".join(rule["사람허용"])
            뒤 = ""
            if rule.get("성별금지") or rule.get("사람금지"):
                막음 = list(rule.get("성별금지", [])) + list(rule.get("사람금지", []))
                뒤 = f", {' · '.join(막음)} 제외"
            return f"{rule['대상']} → {앞} 중에서 짝 짓기{뒤}"
        if rule.get("성별금지"):
            조각.append("/".join(rule["성별금지"]) + "학생")
        if rule.get("사람금지"):
            조각.append(" · ".join(rule["사람금지"]))
        return f"{rule['대상']} → " + ", ".join(조각) + "과(와) 짝이 되지 않게"
    if k == "무리제한":
        return (" · ".join(rule["대상들"])
                + f" → 한 번에 {rule.get('최대인원', 2)}명까지만 붙어 앉기")
    if k == "일부짝":
        영역 = []
        if rule.get("행범위"):
            영역.append(_row_text(rule["행범위"]))
        if rule.get("열범위"):
            영역.append(_col_text(rule["열범위"]))
        간격 = int(rule.get("나머지최소거리", DEFAULT_MIN_DISTANCE)) - 1
        return (" · ".join(rule["대상들"]) + f" 중 무작위 {rule.get('인원', 2)}명 → "
                + " ".join(영역) + f" 짝으로 배치, 나머지와는 사이 {간격}칸 이상")
    if k == "빈자리":
        자리 = ", ".join(f"{r}행 {c}열" for r, c in rule.get("자리들", []))
        return f"{자리} → 사용하지 않는 빈자리"
    return rule.get("원문", json.dumps(rule, ensure_ascii=False))


def _row_text(행범위) -> str:
    a, b = 행범위
    if (a, b) == (1, 1):
        return "맨 앞줄"
    if (a, b) == (-1, -1):
        return "맨 뒷줄"
    if a == 1:
        return f"앞에서 {b}줄 이내"
    if b == -1 and a < 0:
        return f"뒤에서 {abs(a)}줄 이내"
    fa = f"뒤에서 {abs(a)}번째 줄" if a < 0 else f"{a}행"
    fb = f"뒤에서 {abs(b)}번째 줄" if b < 0 else f"{b}행"
    return fa if fa == fb else f"{fa}~{fb}"


def _col_text(열범위) -> str:
    if 열범위 == "가운데":
        return "가운데 열"
    if 열범위 == "창가":
        return "창가 쪽"
    if 열범위 == "복도":
        return "복도 쪽"
    a, b = 열범위
    fa = f"오른쪽에서 {abs(a)}번째 열" if a < 0 else f"{a}열"
    fb = f"오른쪽에서 {abs(b)}번째 열" if b < 0 else f"{b}열"
    return fa if fa == fb else f"{fa}~{fb}"


# ------------------------------------------------------------ 조건 컴파일 --

def _resolve_span(범위, n: int, 교실: dict | None = None) -> tuple[int, int]:
    """범위 표기를 실제 (시작, 끝) 번호로 바꾼다. 음수는 뒤에서부터 센다."""
    교실 = 교실 or {}
    if 범위 == "가운데":
        return (n // 2 + 1, n // 2 + 1) if n % 2 else (n // 2, n // 2 + 1)
    if 범위 == "창가":
        c = 1 if 교실.get("창가", "왼쪽") == "왼쪽" else n
        return (c, c)
    if 범위 == "복도":
        c = n if 교실.get("창가", "왼쪽") == "왼쪽" else 1
        return (c, c)
    a, b = 범위
    a = a if a > 0 else n + 1 + a
    b = b if b > 0 else n + 1 + b
    a, b = max(1, min(a, n)), max(1, min(b, n))
    return (min(a, b), max(a, b))


def 영역조건(rule: dict, rows: int, cols: int, 교실: dict):
    """조건이 가리키는 자리 집합을 판정하는 함수를 돌려준다.

    행범위/열범위 = 이어진 구간([1,2] · "창가" 등, 음수는 뒤에서부터)
    행들/열들     = 떨어져 있어도 되는 번호 목록(예: 열들 [1, 8] → 1열 또는 8열)
    """
    행 = _resolve_span(rule["행범위"], rows, 교실) if rule.get("행범위") else None
    열 = _resolve_span(rule["열범위"], cols, 교실) if rule.get("열범위") else None
    행목록 = {int(n) for n in rule.get("행들", [])} or None
    열목록 = {int(n) for n in rule.get("열들", [])} or None
    자리목록 = {(int(r), int(c)) for r, c in rule.get("자리들", [])} or None

    def 해당(seat) -> bool:
        if 자리목록 is not None and seat not in 자리목록:
            return False
        if 행 and not (행[0] <= seat[0] <= 행[1]):
            return False
        if 열 and not (열[0] <= seat[1] <= 열[1]):
            return False
        if 행목록 and seat[0] not in 행목록:
            return False
        if 열목록 and seat[1] not in 열목록:
            return False
        return True

    return 해당


class Problem:
    """풀이에 필요한 형태로 정리한 배치 문제."""

    def __init__(self, rows, cols, students, seats, domains,
                 adj, near, far, diff_block, gender_pair, 교실,
                 짝제한=None, 무리제한=None):
        self.rows, self.cols = rows, cols
        self.students = students
        self.seats = seats
        self.domains = domains          # 이름 -> [좌석]
        self.adj = adj                  # [(A, B)] 좌우 옆자리
        self.near = near                # [(A, B, 최대거리)]
        self.far = far                  # [(A, B, 최소거리)]
        self.diff_block = diff_block    # [(A, B)]
        self.gender_pair = gender_pair  # 남녀짝 적용 여부
        self.짝제한 = 짝제한 or {}      # 이름 -> {"성별금지"/"사람금지"/"사람허용": set}
        self.막힌자리 = {(r, c) for r in range(1, rows + 1) for c in range(1, cols + 1)
                      if (r, c) not in set(seats)}
        self.무리제한 = 무리제한 or []  # [(이름들, 최대인원)]
        self.교실 = 교실
        self.성별 = {s["이름"]: s.get("성별", "") for s in students}
        self.이웃조건: dict[str, list[tuple]] = {s["이름"]: [] for s in students}
        for a, b in adj:
            self.이웃조건[a].append(("짝꿍", b, 1))
            self.이웃조건[b].append(("짝꿍", a, 1))
        for a, b, d in near:
            self.이웃조건[a].append(("근처", b, d))
            self.이웃조건[b].append(("근처", a, d))
        for a, b, d in far:
            self.이웃조건[a].append(("분리", b, d))
            self.이웃조건[b].append(("분리", a, d))
        for a, b in diff_block:
            self.이웃조건[a].append(("분단분리", b, 0))
            self.이웃조건[b].append(("분단분리", a, 0))

    @property
    def 분단열수(self) -> int:
        return int(self.교실.get("분단열수", DEFAULT_BLOCK_WIDTH))

    def 분단(self, seat) -> int:
        return (seat[1] - 1) // self.분단열수

    def 짝좌석(self, seat):
        """같은 분단에서 좌우로 붙어 있는 짝의 자리(분단이 2열일 때만)."""
        if self.분단열수 != 2:
            return None
        r, c = seat
        return (r, c + 1) if (c - 1) % 2 == 0 and c + 1 <= self.cols else (
            (r, c - 1) if (c - 1) % 2 == 1 else None)


def blocked_seats(settings: dict, rules: list[dict] | None = None) -> set[tuple[int, int]]:
    rules = settings.get("조건", []) if rules is None else rules
    막힌자리 = set()
    for rule in rules:
        if rule.get("종류") == "빈자리":
            for r, c in rule.get("자리들", []):
                막힌자리.add((int(r), int(c)))
    막힌자리 |= 숨김자리(settings)
    return 막힌자리


def build_problem(settings: dict, rules: list[dict] | None = None,
                  행제한: int | None = None) -> Problem:
    rows, cols = grid_size(settings)
    students = list(settings.get("학생") or [])
    if not students:
        raise SeatError("학생 명단이 비어 있습니다.")
    if 빈책상필요(settings):
        students.append({"번호": 0, "이름": 빈책상이름, "성별": ""})
    rules = settings.get("조건", []) if rules is None else rules
    교실 = settings.get("교실") or default_settings()["교실"]

    이름들 = [s["이름"] for s in students]
    막힌자리 = blocked_seats(settings, rules)
    마지막행 = rows if 행제한 is None else max(1, min(int(행제한), rows))
    seats = [(r, c) for r in range(1, 마지막행 + 1) for c in range(1, cols + 1)
             if (r, c) not in 막힌자리]
    if 행제한 is None and len(students) > len([
            (r, c) for r in range(1, rows + 1) for c in range(1, cols + 1)
            if (r, c) not in 막힌자리]):
        raise SeatError(
            f"자리가 부족합니다. 학생 {len(students)}명 / 사용 가능한 자리 {len(seats)}칸 "
            f"(격자 {cols}×{rows}, 빈자리 지정 {len(막힌자리)}칸)"
        )

    domains = {n: list(seats) for n in 이름들}
    if 빈책상이름 in domains:               # 추가로 비는 자리는 기본 격자의 맨 뒷줄에 모은다
        뒷줄 = 기본세로(settings)
        domains[빈책상이름] = [s for s in seats if s[0] == 뒷줄] or list(seats)
    adj, near, far, diff_block = [], [], [], []
    짝제한: dict[str, dict] = {}
    무리제한: list[tuple] = []
    gender_pair = False

    def 확인(name: str, rule: dict) -> None:
        if name not in domains:
            raise SeatError(f"명단에 없는 학생입니다: {name} (조건: {describe_rule(rule)})")

    for rule in rules:
        k = rule.get("종류")
        if k == "빈자리":
            continue
        if k == "희망":        # 소프트 조건 — solve_detail 이 따로 처리한다
            continue
        if k == "남녀짝":
            gender_pair = True
            continue
        if k == "고정":
            확인(rule["대상"], rule)
            자리 = (int(rule["행"]), int(rule["열"]))
            domains[rule["대상"]] = [s for s in domains[rule["대상"]] if s == 자리]
            continue
        if k in ("영역", "금지"):
            확인(rule["대상"], rule)
            해당 = 영역조건(rule, rows, cols, 교실)
            domains[rule["대상"]] = [
                s for s in domains[rule["대상"]] if 해당(s) != (k == "금지")
            ]
            continue
        if k == "짝제한":
            확인(rule["대상"], rule)
            짝제한[rule["대상"]] = {
                "성별금지": {nfc(g) for g in rule.get("성별금지", [])},
                "사람금지": {nfc(n) for n in rule.get("사람금지", [])},
                "사람허용": {nfc(n) for n in rule.get("사람허용", [])},
            }
            continue
        if k == "무리제한":
            for 이름 in rule["대상들"]:
                확인(이름, rule)
            무리제한.append((list(rule["대상들"]), int(rule.get("최대인원", 2))))
            continue
        if k == "일부짝":
            # solve 단계에서 구체적인 조건으로 펼쳐진다(_일부짝_옵션)
            continue
        if k == "짝꿍":
            a, b = rule["대상들"][:2]
            확인(a, rule); 확인(b, rule)
            adj.append((a, b))
            continue
        if k == "근처":
            대상들 = rule["대상들"]
            d = int(rule.get("최대거리", 1))
            for i in range(len(대상들)):
                for j in range(i + 1, len(대상들)):
                    확인(대상들[i], rule); 확인(대상들[j], rule)
                    near.append((대상들[i], 대상들[j], d))
            continue
        if k == "분리":
            대상들 = rule["대상들"]
            d = int(rule.get("최소거리", DEFAULT_MIN_DISTANCE))
            for i in range(len(대상들)):
                for j in range(i + 1, len(대상들)):
                    확인(대상들[i], rule); 확인(대상들[j], rule)
                    far.append((대상들[i], 대상들[j], d))
            continue
        if k == "분단분리":
            대상들 = rule["대상들"]
            for i in range(len(대상들)):
                for j in range(i + 1, len(대상들)):
                    확인(대상들[i], rule); 확인(대상들[j], rule)
                    diff_block.append((대상들[i], 대상들[j]))
            continue
        raise SeatError(f"알 수 없는 조건 종류: {k!r}")

    빈도메인 = [n for n, d in domains.items() if not d]
    if 빈도메인:
        raise SeatError(
            "다음 학생은 조건을 모두 만족하는 자리가 하나도 없습니다: " + ", ".join(빈도메인)
        )

    return Problem(rows, cols, students, seats, domains,
                   adj, near, far, diff_block, gender_pair, 교실,
                   짝제한, 무리제한)


# ---------------------------------------------------------------- 풀이 --

def _dist(s1, s2) -> int:
    return max(abs(s1[0] - s2[0]), abs(s1[1] - s2[1]))


def _짝제한_ok(p: Problem, name: str, seat, 사용중: dict, 배치: dict,
              확정: bool = False) -> bool:
    """'짝(옆자리) 제한'이 걸린 학생의 조건을 확인한다.

    확정=False(탐색 중)에서는 아직 비어 있는 옆자리를 통과시키고,
    확정=True(완성된 배치 검사)에서는 '이 사람들 중에서 짝' 조건을 끝까지 따진다.
    """
    def 통과(제한: dict, 상대: str | None) -> bool:
        허용 = 제한.get("사람허용")
        if 허용:
            if 상대 is None:
                return not 확정
            if 상대 not in 허용:
                return False
        if not 상대:
            return True
        if p.성별.get(상대, "") in 제한["성별금지"]:
            return False
        return 상대 not in 제한["사람금지"]

    제한 = p.짝제한.get(name)
    if 제한:
        짝자리 = p.짝좌석(seat)
        if 짝자리 is None or (제한.get("사람허용") and 짝자리 in p.막힌자리):
            if 제한.get("사람허용"):
                return False            # 짝이 생길 수 없는 자리
        if 짝자리 is not None and not 통과(제한, 사용중.get(짝자리)):
            return False
    for 상대이름, 상대제한 in p.짝제한.items():
        if 상대이름 == name:
            continue
        상대자리 = 배치.get(상대이름)
        if 상대자리 is not None and p.짝좌석(상대자리) == seat:
            if not 통과(상대제한, name):
                return False
    return True


def _무리제한_ok(p: Problem, name: str, seat, 배치: dict) -> bool:
    """'셋 이상 뭉쳐 앉지 않기' 같은 무리 크기 제한."""
    for 이름들, 최대 in p.무리제한:
        if name not in 이름들:
            continue
        자리들 = [(n, 배치[n]) for n in 이름들 if n in 배치 and n != name]
        자리들.append((name, seat))
        남은 = dict(자리들)
        while 남은:
            시작 = next(iter(남은))
            덩어리 = [시작]
            남은.pop(시작)
            i = 0
            while i < len(덩어리):
                기준 = 덩어리[i]
                붙은것 = [n for n, s2 in 남은.items()
                        if _dist(dict(자리들)[기준], s2) <= 1]
                for n in 붙은것:
                    덩어리.append(n)
                    남은.pop(n)
                i += 1
            if len(덩어리) > 최대:
                return False
    return True


def _fits(p: Problem, name: str, seat, 배치: dict, 사용중: dict) -> bool:
    if seat in 사용중:
        return False
    for 종류, 상대, d in p.이웃조건[name]:
        자리2 = 배치.get(상대)
        if 자리2 is None:
            continue
        if 종류 == "짝꿍":
            if seat[0] != 자리2[0] or abs(seat[1] - 자리2[1]) != 1:
                return False
        elif 종류 == "근처":
            if _dist(seat, 자리2) > d:
                return False
        elif 종류 == "분리":
            if _dist(seat, 자리2) < d:
                return False
        elif 종류 == "분단분리":
            if p.분단(seat) == p.분단(자리2):
                return False
    if p.gender_pair:
        내성별 = p.성별.get(name, "")
        짝자리 = p.짝좌석(seat)
        if 내성별 and 짝자리 is not None:
            상대 = 사용중.get(짝자리)
            if 상대 and p.성별.get(상대, "") == 내성별:
                return False
    if p.짝제한 and not _짝제한_ok(p, name, seat, 사용중, 배치):
        return False
    if p.무리제한 and not _무리제한_ok(p, name, seat, 배치):
        return False
    return True


def _최종짝확인(p: Problem, 배치: dict, 사용중: dict) -> bool:
    """완성된 배치에서 '이 사람들 중에서 짝' 조건이 실제로 지켜졌는지."""
    return all(_짝제한_ok(p, 이름, 배치[이름], 사용중,
                        {k: v for k, v in 배치.items() if k != 이름}, 확정=True)
               for 이름 in p.짝제한 if 이름 in 배치)


def _backtrack(p: Problem, 배치: dict, 사용중: dict, rng: random.Random,
               카운터: list[int], 한계: int) -> bool:
    if len(배치) == len(p.students):
        return _최종짝확인(p, 배치, 사용중)
    카운터[0] += 1
    if 카운터[0] > 한계:
        return False

    남은 = [n for n in p.domains if n not in 배치]
    후보목록 = None
    고른이름 = None
    for name in 남은:
        가능 = [s for s in p.domains[name] if _fits(p, name, s, 배치, 사용중)]
        if 후보목록 is None or len(가능) < len(후보목록):
            후보목록, 고른이름 = 가능, name
        if not 가능:
            return False
    rng.shuffle(후보목록)
    for seat in 후보목록:
        배치[고른이름] = seat
        사용중[seat] = 고른이름
        if _backtrack(p, 배치, 사용중, rng, 카운터, 한계):
            return True
        del 배치[고른이름]
        del 사용중[seat]
        if 카운터[0] > 한계:
            return False
    return False


def _시도(settings, rules, 행제한, rng, restarts, node_limit):
    try:
        p = build_problem(settings, rules, 행제한=행제한)
    except SeatError:
        return None
    for _ in range(max(1, restarts)):
        배치: dict = {}
        if _backtrack(p, 배치, {}, rng, [0], node_limit):
            return 배치
    return None


def _최소사용행(settings: dict, rules: list[dict] | None) -> int:
    """학생을 모두 앉히는 데 필요한 최소 줄 수(앞줄부터 셀 때)."""
    rows, cols = grid_size(settings)
    막힌자리 = blocked_seats(settings, rules)
    남은 = len(settings.get("학생") or [])
    for r in range(1, rows + 1):
        남은 -= sum(1 for c in range(1, cols + 1) if (r, c) not in 막힌자리)
        if 남은 <= 0:
            return r
    return rows


def solve(settings: dict, rules: list[dict] | None = None, seed: int | None = None,
          restarts: int = 40, node_limit: int = 20000) -> dict:
    """조건을 만족하는 배치를 찾아 {이름: (행, 열)} 로 돌려준다.

    교실.빈자리 == "뒤쪽"(기본)이면 앞줄부터 채우고 남는 자리는 뒤에 모아 둔다.
    앞줄만으로 조건을 만족할 수 없으면 사용할 줄 수를 한 줄씩 늘려 가며 다시 시도한다.
    """
    rows, _ = grid_size(settings)
    실제조건 = settings.get("조건", []) if rules is None else rules
    build_problem(settings, 실제조건)          # 자리 수·명단 오류를 먼저 알린다
    rng = random.Random(seed)
    정책 = (settings.get("교실") or {}).get("빈자리", "뒤쪽")

    if 정책 == "뒤쪽" and not 빈책상필요(settings):
        시작 = _최소사용행(settings, 실제조건)
        for 행제한 in range(시작, rows):
            배치 = _시도(settings, rules, 행제한, rng, max(4, restarts // 5), node_limit // 3)
            if 배치:
                return 배치
    배치 = _시도(settings, rules, None, rng, restarts, node_limit)
    if 배치:
        return 배치
    raise SeatError("조건을 모두 만족하는 배치를 찾지 못했습니다.")


def solve_detail(settings: dict, rules: list[dict] | None = None, seed: int | None = None,
                 restarts: int = 40, node_limit: int = 20000) -> tuple[dict, list[dict]]:
    """배치와 '들어주지 못한 희망 조건' 목록을 함께 돌려준다.

    희망(소프트) 조건은 가능한 한 많이 지키도록, 하나씩 줄여 가며 시도한다.
    """
    실제조건 = settings.get("조건", []) if rules is None else rules
    희망들 = [r for r in 실제조건 if r.get("종류") == "희망"]
    기본조건 = [r for r in 실제조건 if r.get("종류") != "희망"]
    if any(r.get("종류") == "일부짝" for r in 실제조건) or len(희망들) > 8:
        # 선택지가 많은 문제는 '필수 조건 풀이 + 희망 국소 개선' 쪽이 빠르고 좋다
        배치, 미충족, _ = solve_best(settings, seed=seed)
        return 배치, 미충족
    if not 희망들:
        return solve(settings, 기본조건, seed, restarts, node_limit), []

    def 굳히기(wish: dict) -> dict:
        하드 = dict(wish)
        하드["종류"] = "영역"
        return 하드

    n = len(희망들)
    후보들: list[tuple[int, ...]] = []
    if n <= 10:
        for k in range(n, -1, -1):
            후보들.extend(itertools.combinations(range(n), k))
    else:                                   # 희망이 아주 많으면 뒤에서부터 하나씩 포기
        후보들 = [tuple(range(k)) for k in range(n, -1, -1)]

    for 뽑은것 in 후보들:
        하드조건 = 기본조건 + [굳히기(희망들[i]) for i in 뽑은것]
        마지막 = len(뽑은것) == 0
        try:
            배치 = solve(settings, 하드조건, seed,
                        restarts if 마지막 else max(6, restarts // 4),
                        node_limit)
        except SeatError:
            continue
        return 배치, [희망들[i] for i in range(n) if i not in 뽑은것]
    raise SeatError("희망 조건을 모두 포기해도 배치를 만들 수 없습니다. 다른 조건을 확인해 주세요.")


def diagnose(settings: dict, seed: int | None = None) -> list[dict]:
    """배치가 불가능할 때, 하나만 빼면 풀리는 '충돌 의심 조건'을 찾는다."""
    rules = [r for r in (settings.get("조건") or []) if r.get("종류") != "희망"]
    충돌: list[dict] = []
    for i in range(len(rules)):
        남긴조건 = rules[:i] + rules[i + 1:]
        try:
            solve(settings, rules=남긴조건, seed=seed, restarts=8, node_limit=8000)
        except (SeatError, ValueError):
            continue
        충돌.append(rules[i])
    return 충돌


# ------------------------------------------------------------------ 그리기 --

def _w(text: str) -> int:
    """한글은 두 칸으로 세는 표시 폭."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    남는칸 = max(0, width - _w(text))
    왼쪽 = 남는칸 // 2
    return " " * 왼쪽 + text + " " * (남는칸 - 왼쪽)


def seat_labels(settings: dict, 배치: dict) -> dict:
    labels = {}
    for s in settings.get("학생", []):
        자리 = 배치.get(s["이름"])
        if 자리:
            자리 = (int(자리[0]), int(자리[1]))
            labels[자리] = f"{s['번호']} {s['이름']}"
    return labels


def 표시순서(settings: dict) -> tuple[list[int], list[int], bool]:
    """그림에 찍을 행·열 순서와 교탁을 아래에 둘지 여부.

    교사시점(기본) = 교탁에 서서 학생을 바라본 방향.
      위에서 아래로 뒷줄→앞줄, 왼쪽에서 오른쪽으로 마지막 열→1열, 교탁은 아래.
    학생시점 = 학생이 칠판을 바라본 방향(1행이 맨 위, 1열이 맨 왼쪽, 교탁은 위).
    """
    rows, cols = grid_size(settings)
    보기 = (settings.get("교실") or {}).get("보기", "교사시점")
    if 보기 == "학생시점":
        return list(range(1, rows + 1)), list(range(1, cols + 1)), False
    return list(range(rows, 0, -1)), list(range(cols, 0, -1)), True


def render_text(settings: dict, 배치: dict) -> str:
    """터미널·채팅에 그대로 붙일 수 있는 배치표."""
    rows, cols = grid_size(settings)
    labels = seat_labels(settings, 배치)
    막힌자리 = blocked_seats(settings)
    숨김 = 숨김자리(settings)
    폭 = max([8] + [_w(v) + 2 for v in labels.values()])

    행순서, 열순서, 교탁아래 = 표시순서(settings)
    줄들: list[str] = []
    전체폭 = cols * 폭 + (cols + 1)
    교탁 = "[ 교 탁 ]"
    def 교탁그리기() -> list[str]:
        return [_pad(교탁, 전체폭), _pad("─" * _w(교탁), 전체폭)]

    if not 교탁아래:
        줄들 += 교탁그리기()
    줄들.append("".join(" " + _pad(f"{c}열", 폭) for c in 열순서))
    줄들.append("┌" + "┬".join("─" * 폭 for _ in range(cols)) + "┐")
    for i, r in enumerate(행순서):
        칸들 = []
        for c in 열순서:
            if (r, c) in 숨김:
                칸들.append(" " * 폭)
            elif (r, c) in 막힌자리:
                칸들.append(_pad("✕", 폭))
            else:
                칸들.append(_pad(labels.get((r, c), ""), 폭))
        꼬리 = f"  {r}행" + ("(앞)" if r == 1 else "(뒤)" if r == rows else "")
        줄들.append("│" + "│".join(칸들) + "│" + 꼬리)
        if i < len(행순서) - 1:
            줄들.append("├" + "┼".join("─" * 폭 for _ in range(cols)) + "┤")
    줄들.append("└" + "┴".join("─" * 폭 for _ in range(cols)) + "┘")
    if 교탁아래:
        줄들 += 교탁그리기()
        줄들.append(_pad("(교사 시점 — 교탁에서 학생을 바라본 방향)", 전체폭))
    return "\n".join(줄들)


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


SEAT_W, SEAT_H, GAP, PAD = 132, 76, 14, 44
FONT = ("'Pretendard','Apple SD Gothic Neo','Noto Sans KR','Malgun Gothic',"
        "'NanumGothic',sans-serif")
색 = {"남": ("#e8f1fd", "#8fb6ea"), "여": ("#fdeef3", "#e8a2bd"), "": ("#f2f3f5", "#c3c7cd")}


A4_가로 = (1123, 794)      # A4 가로(297×210mm)를 96dpi 픽셀로 환산한 크기


def _draw_seatmap(settings: dict, 배치: dict, 제목: str | None = None,
                  seat_h: int | None = None, gap: int | None = None,
                  바닥문구: bool = True) -> tuple[list[str], int, int]:
    """배치표 도형들과 그 원본 크기(너비, 높이)를 만든다."""
    SEAT_H = seat_h or globals()["SEAT_H"]
    GAP = gap or globals()["GAP"]
    rows, cols = grid_size(settings)
    막힌자리 = blocked_seats(settings)
    숨김 = 숨김자리(settings)
    자리별 = {}
    for s in settings.get("학생", []):
        자리 = 배치.get(s["이름"])
        if 자리:
            자리별[(int(자리[0]), int(자리[1]))] = s

    행순서, 열순서, 교탁아래 = 표시순서(settings)
    교탁폭, 교탁높이 = 150, 34
    격자폭 = cols * SEAT_W + (cols - 1) * GAP
    머리높이 = 84 if 교탁아래 else 128
    바닥높이 = (46 if 바닥문구 else 24) + (교탁높이 + 22 if 교탁아래 else 0)
    너비 = 격자폭 + PAD * 2
    격자높이 = rows * SEAT_H + (rows - 1) * GAP
    높이 = 머리높이 + 격자높이 + 바닥높이
    제목 = 제목 or "자리 배치표"
    오늘 = date.today().isoformat()

    p: list[str] = []
    p.append(f'<text x="{너비/2:.0f}" y="38" text-anchor="middle" font-size="24" '
             f'font-weight="700" fill="#1f2328">{_esc(제목)}</text>')
    p.append(f'<text x="{너비/2:.0f}" y="60" text-anchor="middle" font-size="13" '
             f'fill="#6b7280">{cols}열 × {기본세로(settings)}행'
             + (f' + 추가 책상 {len(추가자리(settings))}개' if 추가자리(settings) else '')
             + f' · {오늘}</text>')

    # 교탁 — 교사 시점이면 그림 아래쪽(교사가 서는 쪽)에 둔다
    교탁x = (너비 - 교탁폭) / 2
    교탁y = (머리높이 + 격자높이 + 14) if 교탁아래 else 78
    p.append(f'<rect x="{교탁x:.0f}" y="{교탁y:.0f}" width="{교탁폭}" height="{교탁높이}" '
             f'rx="8" fill="#eef2f7" stroke="#9aa4b2"/>')
    p.append(f'<text x="{너비/2:.0f}" y="{교탁y + 22:.0f}" text-anchor="middle" font-size="15" '
             f'fill="#374151" font-weight="600">교 탁 (칠판)</text>')

    for i, r in enumerate(행순서):
        y = 머리높이 + i * (SEAT_H + GAP)
        for j, c in enumerate(열순서):
            x = PAD + j * (SEAT_W + GAP)
            if (r, c) in 숨김:
                continue
            if (r, c) in 막힌자리:
                p.append(f'<rect x="{x}" y="{y}" width="{SEAT_W}" height="{SEAT_H}" rx="10" '
                         f'fill="#fafafa" stroke="#e5e7eb" stroke-dasharray="6 5"/>')
                p.append(f'<text x="{x + SEAT_W/2:.0f}" y="{y + SEAT_H/2 + 5:.0f}" '
                         f'text-anchor="middle" font-size="13" fill="#b0b5bd">빈자리</text>')
                continue
            학생 = 자리별.get((r, c))
            바탕, 테두리 = 색.get((학생 or {}).get("성별", ""), 색[""])
            if 학생 is None:
                바탕, 테두리 = "#ffffff", "#e5e7eb"
            p.append(f'<rect x="{x}" y="{y}" width="{SEAT_W}" height="{SEAT_H}" rx="10" '
                     f'fill="{바탕}" stroke="{테두리}"/>')
            if 학생 is None:
                continue
            가운데 = y + SEAT_H / 2
            p.append(f'<text x="{x + SEAT_W/2:.0f}" y="{가운데 - 8:.0f}" text-anchor="middle" '
                     f'font-size="13" fill="#6b7280">{_esc(학생["번호"])}번</text>')
            p.append(f'<text x="{x + SEAT_W/2:.0f}" y="{가운데 + 17:.0f}" text-anchor="middle" '
                     f'font-size="19" font-weight="600" fill="#1f2328">'
                     f'{_esc(학생["이름"])}</text>')
        p.append(f'<text x="{PAD - 10}" y="{y + SEAT_H/2 + 5:.0f}" text-anchor="end" '
                 f'font-size="12" fill="#9aa4b2">{r}행</text>')

    if 바닥문구:
        창가 = (settings.get("교실") or {}).get("창가", "왼쪽")
        안내 = (f"교사 시점(교탁에서 학생을 바라본 방향) · 아래쪽이 교탁 · "
              f"오른쪽 끝이 1열({_esc(창가)}쪽 창가)"
              if 교탁아래 else
              f"학생 시점 · 위쪽이 교탁 · 왼쪽 끝이 1열({_esc(창가)}쪽 창가)")
        p.append(f'<text x="{PAD}" y="{높이 - 18}" font-size="12" fill="#9aa4b2">'
                 f'{안내}</text>')
    return p, 너비, 높이


def render_svg(settings: dict, 배치: dict, 제목: str | None = None,
               용지: str | None = None) -> str:
    """배치표를 SVG 그림으로 그린다(단독 파일로도 열린다).

    용지="A4가로" 면 A4 가로 한 장에 꽉 차도록 맞춰서 그린다.
    """
    도형, 너비, 높이 = _draw_seatmap(settings, 배치, 제목)
    if 용지 == "A4가로":
        W, H = A4_가로
        여백 = 28
        # 용지를 가장 넓게 쓰는 자리 칸 높이·간격을 고른다(세로 여백 줄이기)
        최적 = None
        for sh, gp in ((SEAT_H, GAP), (92, 18), (108, 20), (124, 24), (140, 26)):
            후보도형, w2, h2 = _draw_seatmap(settings, 배치, 제목, sh, gp, 바닥문구=False)
            k = min((W - 여백 * 2) / w2, (H - 여백 * 2) / h2)
            덮는넓이 = (w2 * k) * (h2 * k)
            if 최적 is None or 덮는넓이 > 최적[0]:
                최적 = (덮는넓이, 후보도형, w2, h2, k)
        _, 도형, 너비, 높이, 배율 = 최적
        tx = (W - 너비 * 배율) / 2
        ty = (H - 높이 * 배율) / 2
        머리 = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
               f'viewBox="0 0 {W} {H}" font-family="{FONT}">',
               f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
               f'<g transform="translate({tx:.1f},{ty:.1f}) scale({배율:.4f})">']
        return "\n".join(머리 + 도형 + ['</g>', '</svg>'])
    머리 = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{너비}" height="{높이}" '
           f'viewBox="0 0 {너비} {높이}" font-family="{FONT}">',
           f'<rect width="{너비}" height="{높이}" fill="#ffffff"/>']
    return "\n".join(머리 + 도형 + ['</svg>'])


def render_a4_html(settings: dict, 배치: dict, 제목: str | None = None) -> str:
    """조건 목록 없이 배치표만 담은 A4 가로 1장짜리 HTML(인쇄·PDF 저장용)."""
    svg = render_svg(settings, 배치, 제목, 용지="A4가로")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>{_esc(제목 or '자리 배치표')}</title>
<style>
  @page {{ size: A4 landscape; margin: 0; }}
  html, body {{ margin: 0; padding: 0; background: #fff; }}
  svg {{ display: block; width: 100%; height: auto; }}
</style>
</head>
<body>
{svg}
</body>
</html>
"""


def render_html(settings: dict, 배치: dict, 제목: str | None = None,
                미충족희망: list[dict] | None = None) -> str:
    """SVG 배치표 + 적용된 조건 목록을 담은 인쇄용 HTML."""
    svg = render_svg(settings, 배치, 제목)
    조건들 = settings.get("조건") or []
    미충족희망 = 미충족희망 or []
    못지킨 = {json.dumps(r, ensure_ascii=False, sort_keys=True) for r in 미충족희망}

    def 표시(r: dict) -> str:
        본문 = _esc(describe_rule(r))
        if json.dumps(r, ensure_ascii=False, sort_keys=True) in 못지킨:
            return f'{본문} <span class="miss">— 이번 배치에서는 못 지킴</span>'
        return 본문

    항목 = "\n".join(f"      <li>{표시(r)}</li>" for r in 조건들) \
        or "      <li>등록된 조건 없음</li>"
    rows, cols = grid_size(settings)
    제목 = 제목 or "자리 배치표"
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(제목)}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ margin: 0; padding: 24px 16px 48px; background: #f6f7f9; color: #1f2328;
         font-family: {FONT}; }}
  .wrap {{ max-width: 1000px; margin: 0 auto; }}
  .card {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 14px;
           padding: 20px; margin-bottom: 18px; overflow-x: auto; }}
  h2 {{ font-size: 16px; margin: 0 0 10px; }}
  ul {{ margin: 0; padding-left: 20px; line-height: 1.8; font-size: 14px; }}
  .meta {{ color: #6b7280; font-size: 13px; }}
  .miss {{ color: #b4483f; font-weight: 600; }}
  svg {{ max-width: 100%; height: auto; }}
  @media print {{ body {{ background: #fff; padding: 0; }}
                  .card {{ border: none; padding: 0; }} }}
</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
{svg}
    </div>
    <div class="card">
      <h2>적용된 배치 조건</h2>
      <ul>
{항목}
      </ul>
      <p class="meta">격자 {cols}열 × {rows}행 · 학생 {len(settings.get('학생') or [])}명 ·
         생성일 {date.today().isoformat()}</p>
    </div>
  </div>
</body>
</html>
"""


def write_outputs(settings: dict, 배치: dict, out_dir: Path,
                  제목: str | None = None, stem: str | None = None,
                  미충족희망: list[dict] | None = None, A4: bool = True) -> dict:
    """배치표를 HTML·SVG 파일로 저장하고 경로를 돌려준다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or "배치표_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    html_path = out_dir / f"{stem}.html"
    svg_path = out_dir / f"{stem}.svg"
    html_path.write_text(render_html(settings, 배치, 제목, 미충족희망), encoding="utf-8")
    svg_path.write_text(render_svg(settings, 배치, 제목), encoding="utf-8")
    결과 = {"html": html_path, "svg": svg_path}
    if A4:
        a4_html = out_dir / f"{stem}_A4.html"
        a4_svg = out_dir / f"{stem}_A4.svg"
        a4_html.write_text(render_a4_html(settings, 배치, 제목), encoding="utf-8")
        a4_svg.write_text(render_svg(settings, 배치, 제목, 용지="A4가로"), encoding="utf-8")
        결과.update({"A4_html": a4_html, "A4_svg": a4_svg})
    return 결과


# ------------------------------------------------- 기존 배치 최소 수정 --

def _희망도메인(settings: dict, rules: list[dict], seats: list) -> dict:
    """희망 조건별로 앉을 수 있는 자리 집합."""
    rows, cols = grid_size(settings)
    교실 = settings.get("교실") or {}
    허용: dict[str, set] = {}
    for rule in rules:
        if rule.get("종류") != "희망":
            continue
        해당 = 영역조건(rule, rows, cols, 교실)
        후보 = {s for s in seats if 해당(s)}
        이름 = rule["대상"]
        허용[이름] = 허용[이름] & 후보 if 이름 in 허용 else 후보
    return 허용


def _비용(p: Problem, 배치: dict, 희망: dict, 원본: dict) -> tuple[int, int, int]:
    """(필수 조건 위반 수, 희망 조건 위반 수, 원래 자리에서 옮긴 사람 수)."""
    하드 = sum(1 for 이름, 자리 in 배치.items() if 자리 not in p.domains[이름])
    하드 += len(배치) - len(set(배치.values()))     # 자리 겹침
    확인함 = set()
    for 이름 in 배치:
        for 종류, 상대, d in p.이웃조건[이름]:
            열쇠 = (*sorted((이름, 상대)), 종류, d)
            if 열쇠 in 확인함:
                continue
            확인함.add(열쇠)
            s1, s2 = 배치[이름], 배치.get(상대)
            if s2 is None:
                continue
            if 종류 == "짝꿍" and not (s1[0] == s2[0] and abs(s1[1] - s2[1]) == 1):
                하드 += 1
            elif 종류 == "근처" and _dist(s1, s2) > d:
                하드 += 1
            elif 종류 == "분리" and _dist(s1, s2) < d:
                하드 += 1
            elif 종류 == "분단분리" and p.분단(s1) == p.분단(s2):
                하드 += 1
    if p.gender_pair:
        자리별 = {자리: 이름 for 이름, 자리 in 배치.items()}
        for 자리, 이름 in 자리별.items():
            짝 = p.짝좌석(자리)
            if 짝 and 짝 in 자리별 and 자리 < 짝:
                a, b = p.성별.get(이름, ""), p.성별.get(자리별[짝], "")
                if a and b and a == b:
                    하드 += 1
    사용중 = {자리: 이름 for 이름, 자리 in 배치.items()}
    for 이름, 자리 in 배치.items():
        if p.짝제한 and not _짝제한_ok(p, 이름, 자리, 사용중,
                                  {k: v for k, v in 배치.items() if k != 이름},
                                  확정=True):
            하드 += 1
        if p.무리제한 and not _무리제한_ok(
                p, 이름, 자리, {k: v for k, v in 배치.items() if k != 이름}):
            하드 += 1
    소프트 = sum(1 for 이름, 허용 in 희망.items() if 배치.get(이름) not in 허용)
    이동 = sum(1 for 이름, 자리 in 배치.items()
              if 이름 in 원본 and tuple(원본[이름]) != 자리)
    return 하드, 소프트, 이동


def _위반학생(p: Problem, 배치: dict, 희망: dict) -> list[str]:
    """지금 조건을 어기고 있는(=옮길 이유가 있는) 학생 이름."""
    걸린사람: set[str] = set()
    for 이름, 자리 in 배치.items():
        if 자리 not in p.domains[이름]:
            걸린사람.add(이름)
        for 종류, 상대, d in p.이웃조건[이름]:
            자리2 = 배치.get(상대)
            if 자리2 is None:
                continue
            나쁨 = ((종류 == "짝꿍" and not (자리[0] == 자리2[0]
                                        and abs(자리[1] - 자리2[1]) == 1))
                  or (종류 == "근처" and _dist(자리, 자리2) > d)
                  or (종류 == "분리" and _dist(자리, 자리2) < d)
                  or (종류 == "분단분리" and p.분단(자리) == p.분단(자리2)))
            if 나쁨:
                걸린사람.update((이름, 상대))
    if p.gender_pair:
        자리별 = {자리: 이름 for 이름, 자리 in 배치.items()}
        for 자리, 이름 in 자리별.items():
            짝 = p.짝좌석(자리)
            if 짝 and 짝 in 자리별:
                a, b = p.성별.get(이름, ""), p.성별.get(자리별[짝], "")
                if a and b and a == b:
                    걸린사람.update((이름, 자리별[짝]))
    사용중 = {자리: 이름 for 이름, 자리 in 배치.items()}
    for 이름, 자리 in 배치.items():
        나머지 = {k: v for k, v in 배치.items() if k != 이름}
        if p.짝제한 and not _짝제한_ok(p, 이름, 자리, 사용중, 나머지, 확정=True):
            걸린사람.add(이름)
            짝자리 = p.짝좌석(자리)
            if 짝자리 and 짝자리 in 사용중:
                걸린사람.add(사용중[짝자리])
        if p.무리제한 and not _무리제한_ok(p, 이름, 자리, 나머지):
            걸린사람.add(이름)
    걸린사람.update(이름 for 이름, 허용 in 희망.items()
                 if 배치.get(이름) not in 허용)
    return sorted(걸린사람)


def _흔들기(p: Problem, 배치: dict, 희망: dict, rng: random.Random) -> None:
    """한 칸씩 맞바꾸는 것만으로 못 빠져나오는 국소 최적에서 벗어나기.

    조건을 어기고 있는 학생 → 그 학생이 원하는 자리의 주인 → … 으로 사슬을 만든 뒤
    사슬 전체를 한 칸씩 돌린다(여러 명이 동시에 자리를 바꾸는 효과).
    """
    이름들 = list(배치)
    자리주인 = {자리: 이름 for 이름, 자리 in 배치.items()}
    사슬 = [rng.choice(_위반학생(p, 배치, 희망) or 이름들)]
    for _ in range(rng.randint(1, 4)):
        현재 = 사슬[-1]
        목표 = sorted(희망.get(현재, set()) - {배치[현재]}) \
            or [자리 for 자리 in p.seats if 자리 != 배치[현재]]
        다음 = 자리주인.get(rng.choice(목표))
        if 다음 is None or 다음 in 사슬:
            break
        사슬.append(다음)
    if len(사슬) < 2:
        a, b = rng.sample(이름들, 2)
        배치[a], 배치[b] = 배치[b], 배치[a]
        return
    자리들 = [배치[n] for n in 사슬]
    for i, 이름 in enumerate(사슬):          # 사슬을 한 칸씩 회전
        배치[이름] = 자리들[(i + 1) % len(사슬)]


def _국소개선(p: Problem, 배치: dict, 희망: dict, 원본: dict, rng: random.Random,
            반복: int = 400, 인내: int = 40) -> tuple[dict, tuple]:
    """자리를 맞바꿔 가며 비용(필수 위반 → 희망 위반 → 이동 인원)을 낮춘다."""
    배치 = dict(배치)
    이름들 = list(배치)
    최선배치, 최선비용 = dict(배치), _비용(p, 배치, 희망, 원본)
    for _ in range(반복):
        현재 = _비용(p, 배치, 희망, 원본)
        if 현재[0] == 0 and 현재[1] == 0:
            break
        빈자리목록 = [s for s in p.seats if s not in set(배치.values())]
        움직일사람 = _위반학생(p, 배치, 희망) or 이름들
        개선 = None
        for a in 움직일사람:
            원래a = 배치[a]
            for b in (x for x in 이름들 if x != a):
                배치[a], 배치[b] = 배치[b], 배치[a]
                비용 = _비용(p, 배치, 희망, 원본)
                배치[a], 배치[b] = 원래a, 배치[a]
                if 개선 is None or 비용 < 개선[0]:
                    개선 = (비용, ("교환", a, b))
            for 자리 in 빈자리목록:
                배치[a] = 자리
                비용 = _비용(p, 배치, 희망, 원본)
                배치[a] = 원래a
                if 개선 is None or 비용 < 개선[0]:
                    개선 = (비용, ("이동", a, 자리))
        if 개선 and 개선[0] < 현재:
            종류, a, 대상 = 개선[1]
            if 종류 == "교환":
                배치[a], 배치[대상] = 배치[대상], 배치[a]
            else:
                배치[a] = 대상
        else:                                   # 막히면 흔들어 준다
            _흔들기(p, 배치, 희망, rng)
            인내 -= 1
            if 인내 <= 0:
                break
        비용 = _비용(p, 배치, 희망, 원본)
        if 비용 < 최선비용:
            최선배치, 최선비용 = dict(배치), 비용
    return 최선배치, 최선비용


def _일부짝_옵션(settings: dict, rule: dict, rng: random.Random) -> list[list[dict]]:
    """'넷 중 무작위 둘은 이 구역에 짝으로' 조건을 구체적인 조건 묶음들로 펼친다."""
    rows, cols = grid_size(settings)
    교실 = settings.get("교실") or {}
    분단열수 = int(교실.get("분단열수", DEFAULT_BLOCK_WIDTH))
    해당 = 영역조건(rule, rows, cols, 교실)
    막힌자리 = blocked_seats(settings)
    대상들 = list(rule["대상들"])
    인원 = int(rule.get("인원", 2))
    거리 = int(rule.get("나머지최소거리", DEFAULT_MIN_DISTANCE))
    if 인원 != 2:
        raise SeatError("'일부짝' 조건은 두 명 단위로만 지정할 수 있습니다.")

    자리쌍들 = []
    for r in range(1, rows + 1):
        for c in range(1, cols + 1):
            if (c - 1) % 분단열수 != 0 or c + 1 > cols:
                continue
            쌍 = ((r, c), (r, c + 1))
            if all(해당(x) and x not in 막힌자리 for x in 쌍):
                자리쌍들.append(쌍)

    옵션: list[list[dict]] = []
    for 둘 in itertools.combinations(대상들, 2):
        나머지 = [n for n in 대상들 if n not in 둘]
        for 쌍 in 자리쌍들:
            for 순서 in itertools.permutations(둘):
                묶음 = [{"종류": "고정", "대상": 순서[i],
                       "행": 쌍[i][0], "열": 쌍[i][1]} for i in range(2)]
                묶음 += [{"종류": "분리", "대상들": [a, b], "최소거리": 거리}
                       for a in 둘 for b in 나머지]
                옵션.append(묶음)
    rng.shuffle(옵션)
    return 옵션


def solve_best(settings: dict, seed: int | None = None, 시도: int = 8,
               개선반복: int = 400) -> tuple[dict, list[dict], list[dict]]:
    """필수 조건을 모두 지키면서 희망 조건을 최대한 많이 들어주는 배치를 찾는다.

    돌려주는 값: (배치, 못 지킨 희망 조건, 실제로 적용된 조건 목록)
    """
    규칙 = list(settings.get("조건") or [])
    rng = random.Random(seed)
    일부짝들 = [r for r in 규칙 if r.get("종류") == "일부짝"]
    기타 = [r for r in 규칙 if r.get("종류") != "일부짝"]
    옵션목록 = [_일부짝_옵션(settings, r, rng) for r in 일부짝들] or [[[]]]

    최고 = None
    시도수 = 0
    for 조합 in itertools.product(*옵션목록):
        확장 = 기타 + [r for 묶음 in 조합 for r in 묶음]
        기본 = [r for r in 확장 if r.get("종류") != "희망"]
        try:
            배치 = solve(settings, 기본, seed=rng.randrange(10 ** 6), restarts=20)
        except SeatError:
            continue
        시도수 += 1
        p = build_problem(settings, 기본)
        희망 = _희망도메인(settings, 확장, p.seats)
        배치, 비용 = _국소개선(p, 배치, 희망, {}, rng, 개선반복)
        if 비용[0] == 0 and (최고 is None or 비용[:2] < 최고[1][:2]):
            최고 = (배치, 비용, 확장)
            if 비용[1] == 0:
                break
        if 시도수 >= 시도:
            break

    if 최고 is None:
        raise SeatError("필수 조건을 모두 만족하는 배치를 찾지 못했습니다.")
    배치, _, 확장 = 최고
    미충족 = []
    rows, cols = grid_size(settings)
    교실 = settings.get("교실") or {}
    for r in 확장:
        if r.get("종류") != "희망":
            continue
        if not 영역조건(r, rows, cols, 교실)(배치[r["대상"]]):
            미충족.append(r)
    return 배치, 미충족, 확장


def _일부짝_굳히기(settings: dict, rules: list[dict], 배치: dict) -> list[dict]:
    """이미 '일부짝' 조건을 만족하고 있으면 그 선택을 그대로 굳혀서 돌려준다."""
    rows, cols = grid_size(settings)
    교실 = settings.get("교실") or {}
    결과: list[dict] = []
    for rule in rules:
        if rule.get("종류") != "일부짝":
            결과.append(rule)
            continue
        해당 = 영역조건(rule, rows, cols, 교실)
        대상들 = rule["대상들"]
        안 = [n for n in 대상들 if n in 배치 and 해당(tuple(배치[n]))]
        if len(안) != int(rule.get("인원", 2)) or len(안) != 2:
            결과.append(rule)
            continue
        a, b = (tuple(배치[n]) for n in 안)
        if a[0] != b[0] or abs(a[1] - b[1]) != 1:
            결과.append(rule)
            continue
        거리 = int(rule.get("나머지최소거리", DEFAULT_MIN_DISTANCE))
        나머지 = [n for n in 대상들 if n not in 안]
        결과 += [{"종류": "고정", "대상": n, "행": tuple(배치[n])[0],
                 "열": tuple(배치[n])[1], "원문": rule.get("원문", "")} for n in 안]
        결과 += [{"종류": "분리", "대상들": [x, y], "최소거리": 거리}
                for x in 안 for y in 나머지]
    return 결과


def repair_detail(settings: dict, 기존배치: dict, seed: int | None = None,
                  반복: int = 400) -> tuple[dict, list[dict], list[str]]:
    """기존 배치를 최대한 유지한 채 조건 위반만 고친다.

    돌려주는 값: (새 배치, 못 지킨 희망 조건, 자리가 바뀐 학생 이름 목록)
    고칠 수 없으면 처음부터 새로 배치한다.
    """
    rules = _일부짝_굳히기(settings, settings.get("조건") or [], 기존배치)
    if any(r.get("종류") == "일부짝" for r in rules):
        # 지금 배치가 선택형 조건을 만족하지 못하면 처음부터 다시 고른다
        배치, 미충족, _ = solve_best(settings, seed=seed)
        바뀐 = [이름 for 이름, 자리 in 배치.items()
               if 이름 in 기존배치 and tuple(기존배치[이름]) != 자리]
        return 배치, 미충족, sorted(바뀐)
    기본조건 = [r for r in rules if r.get("종류") != "희망"]
    p = build_problem(settings, 기본조건)
    rng = random.Random(seed)
    희망 = _희망도메인(settings, rules, p.seats)

    원본 = {이름: tuple(자리) for 이름, 자리 in 기존배치.items()}
    남은자리 = [s for s in p.seats if s not in set(원본.values())]
    rng.shuffle(남은자리)
    배치 = {}
    for 학생 in p.students:                     # 명단이 바뀌었을 수도 있으므로 보정
        이름 = 학생["이름"]
        자리 = 원본.get(이름)
        if 자리 is None or 자리 not in p.seats or 자리 in 배치.values():
            자리 = 남은자리.pop()
        배치[이름] = 자리

    배치, 비용 = _국소개선(p, 배치, 희망, 원본, rng, 반복)
    if 비용[0] > 0:                             # 고치지 못하면 처음부터 다시
        배치, 미충족 = solve_detail(settings, seed=seed)
        바뀐 = [이름 for 이름, 자리 in 배치.items()
               if 이름 in 원본 and tuple(원본[이름]) != 자리]
        return 배치, 미충족, sorted(바뀐)

    미충족 = [r for r in rules if r.get("종류") == "희망"
             and 배치.get(r["대상"]) not in 희망.get(r["대상"], set())]
    바뀐 = [이름 for 이름, 자리 in 배치.items()
           if 이름 in 원본 and tuple(원본[이름]) != 자리]
    return 배치, 미충족, sorted(바뀐)
