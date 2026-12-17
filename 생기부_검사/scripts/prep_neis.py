#!/usr/bin/env python3
"""parse_neis.py 결과에 영역별 글자 수 한도·유사도 비교 묶음·검사 종류를 붙인다.

사용법: python3 prep_neis.py records.json prepared.json [올해=2026] [올해학년=3]

- 세특: 과목·학기별 한 건, 한도 500자, 같은 반·과목·학기끼리 유사도 비교
- 창체(자율·동아리·진로): 한도 500자(학년 단위), 같은 반·영역끼리 비교
- 행특: 올해는 300자, 과년도는 500자(2025 기재요령 [참고7], 개정사항 S27). 과년도는 그때 반이 달라 유사도 비교 제외
- 봉사 활동내용: 실적별 50자(2026 기준). 유사도 비교 제외
- 독서: '도서명(저자)' 형식·금지 사항만 확인(도서명은 고유명사라 맞춤법 검사 제외). 한도는 학년·과목 합계로 따로 계산
- 진로 희망분야·출결 특기사항: 기재요령 위반 여부만
"""
import json
import sys
from collections import defaultdict

src, dst = sys.argv[1], sys.argv[2]
YEAR = int(sys.argv[3]) if len(sys.argv) > 3 else 2026
GRADE = sys.argv[4] if len(sys.argv) > 4 else "3"
recs = json.load(open(src, encoding="utf-8"))
NARR = ["banned", "special", "english", "ending", "spell", "spacing", "pred", "view"]
for r in recs:
    k = r["kind"]
    if k == "세특":
        r["영역"] = f"{r['영역']} {r.get('학기', '')}학기"
        r["limit"] = 500
        r["simkey"] = f"{r['반']}|{r['영역']}"
        r["checks"] = NARR
    elif k == "창체":
        # 동아리활동은 부서별 한도(정규 800Byte, 스포츠클럽 학기별 300Byte, K2)를 auto_check에서 따로 검사
        r["limit"] = None if r["영역"] == "동아리활동" else 500
        r["simkey"] = f"{r['반']}|{r['영역']}"
        r["checks"] = NARR
    elif k == "행특":
        if r["학년"] == GRADE:
            r["limit"] = 300
            r["simkey"] = f"{r['반']}|행특 {GRADE}학년"
        else:
            yr = YEAR - (int(GRADE) - int(r["학년"]))
            r["영역"] = f"행특(과년도 {r['학년']}학년·{yr})"
            r["limit"] = 500
            r["nosim"] = True
        r["checks"] = NARR
    elif k == "봉사":
        r["limit"] = 50
        r["nosim"] = True
        r["checks"] = ["banned", "special", "english", "spell", "spacing"]
    elif k == "독서":
        r["영역"] = f"{r['영역']} {r.get('학년도', '')} {r.get('학기', '')}학기"
        r["limit"] = None
        r["nosim"] = True
        r["checks"] = ["special"]
    elif k == "창체-희망분야":
        r["limit"] = None
        r["nosim"] = True
        r["checks"] = ["banned", "english", "spell"]
    elif k == "출결":
        r["limit"] = 500
        r["nosim"] = True
        r["checks"] = ["banned", "special", "english", "spell"]

# 독서: 학년·과목별 합계 글자 수(공통 500자, 과목별 250자, 학년 단위)
tot = defaultdict(int)
for r in recs:
    if r["kind"] == "독서":
        tot[(r["번호"], r.get("학년도"), r.get("과목"))] += len(r["text"])
for (num, yr, subj), n in sorted(tot.items()):
    lim = 500 if subj == "공통" else 250
    if n > lim:
        print(f"독서 한도 초과: {num}번 {yr} {subj} {n}자 > {lim}자")
json.dump(recs, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"{len(recs)}건 저장")
