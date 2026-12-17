#!/usr/bin/env python3
"""생기부 문구 1차 자동 검사 → 후보(findings) JSON 생성.

사용법:
    python3 auto_check.py 입력파일(.xlsx/.csv/.txt) 출력.json [--ngram 6] [--threshold 0.25]

입력 형식
  - .xlsx/.csv : 첫 행이 머리글. 열 이름에 아래 낱말이 들어 있으면 자동 인식한다.
        반 | 번호(또는 학번) | 이름(또는 성명) | 영역(또는 항목·과목) | 내용(또는 문구·특기사항·의견)
    '내용' 열은 필수, 나머지는 없으면 빈칸으로 둔다. 학번(5자리)만 있으면 2~3번째 자리를 반으로 쓴다.
  - .txt : 학생 한 명당 한 덩어리(빈 줄로 구분). 첫 줄이 `반|번호|이름|영역` 형식이면 머리 정보로 쓰고,
    아니면 전체를 내용으로 본다.

자동 검사는 '후보'만 만든다. Claude가 원문 전체를 직접 다시 읽어 오탐을 지우고 빠진 것을 더한 뒤
build_excel.py로 엑셀을 만든다(생기부_검사/CLAUDE.md 참고).
"""
import csv
import json
import re
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

# ---------------------------------------------------------------------------
# 1) 기재요령 금지·지양 사항 키워드 (후보 탐지용, 근거 쪽수 포함)
# ---------------------------------------------------------------------------
REF_YUI = "02_유의사항 p18-19"
BANNED = [
    # (정규식, 사유, 근거)
    (r"TOEIC|TOEFL|TEPS|HSK|JLPT|JPT|DELF|DALF|TESTDAF|TestDaF|DSH|DSD|TORFL|DELE|토익|토플|텝스|한자능력검정|한자급수|상무한검|실용한자|한자자격",
     "공인어학시험 참여 사실·성적은 어떤 항목에도 기재 불가", REF_YUI + " 3-가"),
    (r"대회|경시|올림피아드|경진|공모전|콘테스트|입상|금상|은상|동상|최우수상|우수상|장려상|준우승|우승",
     "교내·외 대회 참여 사실·성적·수상 실적은 '수상경력' 외 기재 불가(대회를 단순 행사로 바꿔 쓰는 것도 불가)", REF_YUI + " 3-나, 12b p104"),
    (r"표창장|감사장|공로상|교외상",
     "교외 기관·단체(장)에게 받은 상(표창장·감사장·공로상 포함) 기재 불가", REF_YUI + " 3-다"),
    (r"인증시험|자격증|자격시험|급수\s*취득|급을\s*취득",
     "인증시험 참여·성적, 자격증 명칭·취득 사실 기재 불가", REF_YUI + " 3-라·파"),
    (r"소논문|논문|학회|학술지|투고|연구\s*보고서",
     "논문 투고·등재·발표, 연구보고서(소논문) 관련 사항 기재 불가", REF_YUI + " 3-바, 12b p104"),
    (r"출간|출판|저서를",
     "도서 출간 사실 기재 불가", REF_YUI + " 3-사"),
    (r"특허|실용신안|상표\s*(?:출원|등록)|디자인\s*(?:출원|등록)|출원",
     "지식재산권 출원·등록 사실 기재 불가", REF_YUI + " 3-아"),
    (r"해외|어학\s*연수|유학",
     "어학연수·봉사활동 등 해외 활동실적 기재 불가", REF_YUI + " 3-자"),
    (r"아버지|어머니|부모님|아빠|엄마|부친|모친|삼촌|이모(?!저모|작)부?|고모부?|외삼촌|할아버지|할머니|친척|가업",
     "부모(친인척 포함)의 사회·경제적 지위(직업·직장·직위 등)를 암시하는 내용인지 확인", REF_YUI + " 3-차"),
    (r"가정\s*환경|한부모|조손|기초\s*생활\s*수급|차상위|상담\s*내용|상담에서",
     "가정환경·상담 내용 등 지나치게 개인적인 정보는 입력하지 않음", "15_행특 p116, K1 p3"),
    (r"장학생|장학금",
     "장학생·장학금 관련 내용 기재 불가", REF_YUI + " 3-카"),
    (r"[가-힣]{2,}대학교|[가-힣]{2,}대학(?!생|원|입시)|[가-힣]+대\s*(?:교수|병원|학생)",
     "구체적인 특정 대학명 기재 불가", REF_YUI + " 3-타"),
    (r"학원|과외|인강|사교육|문화센터",
     "사교육·학교 밖 기관 관련 내용 기재 불가(학교교육계획에 따른 활동만 기재)", REF_YUI + " 1·2, 10_창체 p77"),
    (r"방과\s*후|방과후학교",
     "방과후학교 활동은 세특·행특 등 어떤 항목에도 기재 불가", "12b p104, 15_행특 p116"),
    (r"K-?MOOC|MOOC|KOCW",
     "K-MOOC·MOOC·KOCW 관련 사항 기재 불가", "12b p104"),
    (r"유네스코|유니세프|(?<![가-힣])유엔|(?<![A-Za-z])UN(?![A-Za-z])|(?<![A-Za-z])EU(?![A-Za-z])|OECD|WHO|통계청|금융감독원|경찰서|소방서|박물관|미술관|과학관|도서관(?=에서|을 방문)",
     "기관명 입력 불가 — 일반 명사로 바꾸기(국제기구, 국가 통계 기관, 지역 박물관 등). 교육관련기관만 허용", REF_YUI + " 3-타, K1 p1, K2 p3"),
    (r"유튜브|YouTube|네이버|구글|Google|카카오톡|카카오|삼성|애플|넷플릭스|챗\s*GPT|ChatGPT|오픈\s*AI|OpenAI|제미나이|Gemini|클로드|Claude|뤼튼|인스타그램|틱톡|페이스북|엑셀|파워포인트|한글\s*프로그램|캔바|Canva|패들렛|Padlet|미리캔버스|띵커벨|구글\s*클래스룸|줌|Zoom",
     "특정 상호명(기업·서비스명) 기재 불가 — 일반 명칭(동영상 공유 플랫폼, 생성형 AI 도구 등)으로 바꿀 것", REF_YUI + " 3-타"),
    (r"[가-힣]{2,4}\s*(?:강사|작가|교수|박사)(?:님)?(?:의|가|를|와|과|에게)",
     "특정 강사명(참여한 강의의 강사) 기재 불가 — 이름이 들어갔는지 확인", REF_YUI + " 3-타"),
    (r"영재교육원|영재학급|영재학교",
     "영재교육 이수 내용은 '세특의 영재교육 기록사항'에만, 기관 명칭 없이 입력(행특·창체 불가)", "12b p104, 15_행특 p116"),
]

# 특수문자·문단 구분 기호(번호) 지양
SPECIAL_RE = re.compile(r"[※★☆●○◎◆◇■□▲△▶▷►•·∙‣▪→←↑↓~!?♥♡&#@^*_=+<>|\\;]|[①-⑳]|(?:^|\s)(?:\d{1,2}[.)]|[가나다라마바사아자차카타파하][.)]|-)\s")
SPECIAL_ALLOWED_CTX = re.compile(r"\d{4}\.\d{2}\.\d{2}\.")  # 날짜(2026.03.04.)는 허용

# 영문: 일반화된 명사·단위만 허용
EN_ALLOW = {"CEO", "PD", "UCC", "IT", "POP", "CF", "TV", "PAPS", "SNS", "PPT", "AI",
            "cm", "mm", "m", "km", "kg", "g", "mg", "L", "mL", "ml", "kcal", "℃", "PC", "DNA",
            "CO", "pH", "UN", "QR", "VR", "AR", "3D", "OX", "UCC", "SW", "ICT", "STEAM"}

# 맞춤법 자주 틀리는 표현 (오류 정규식, 바른 표기, 설명)
SPELL = [
    (r"되요", "돼요", "'되어요'의 준말은 '돼요'"),
    (r"됬", "됐", "'되었-'의 준말은 '됐-'"),
    (r"(?<![가-힣])안되(?=서|었|어|ㅆ|면|는|고|지|기|ㅁ)", "안 되", "부정 부사 '안'은 띄어 씀('안되다'는 '딱하다'의 뜻일 때만 붙임)"),
    (r"되서", "돼서", "'되어서'의 준말은 '돼서'"),
    (r"몇일", "며칠", "'몇일'은 '며칠'의 잘못"),
    (r"할께|할꺼|할껄", "할게/할거/할걸", "'-ㄹ게', '-ㄹ 거'로 적음"),
    (r"웬지", "왠지", "'왜인지'의 준말은 '왠지'"),
    (r"왠만|왠일", "웬만/웬일", "'웬'으로 적음"),
    (r"금새", "금세", "'금시에'의 준말은 '금세'"),
    (r"오랫만", "오랜만", "'오래간만'의 준말은 '오랜만'"),
    (r"역활", "역할", "'역할'이 표준어"),
    (r"희안", "희한", "'희한하다'가 표준어"),
    (r"일일히", "일일이", "'-이'로 적는 부사"),
    (r"깨끗히", "깨끗이", "'-이'로 적는 부사"),
    (r"틈틈히", "틈틈이", "'-이'로 적는 부사"),
    (r"곰곰히", "곰곰이", "'-이'로 적는 부사"),
    (r"번번히", "번번이", "'-이'로 적는 부사"),
    (r"꾸준이", "꾸준히", "'-히'로 적는 부사"),
    (r"꼼꼼이", "꼼꼼히", "'-히'로 적는 부사"),
    (r"솔직이", "솔직히", "'-히'로 적는 부사"),
    (r"열심이", "열심히", "'-히'로 적는 부사"),
    (r"조용이", "조용히", "'-히'로 적는 부사"),
    (r"익숙이", "익숙히", "'-히'로 적는 부사"),
    (r"일찌기", "일찍이", "'일찍이'가 표준어"),
    (r"바램", "바람", "'바라다'의 명사형은 '바람'"),
    (r"설레임", "설렘", "'설레다'의 명사형은 '설렘'"),
    (r"들어나|들어내", "드러나/드러내", "'드러나다', '드러내다'로 적음"),
    (r"어의없", "어이없", "'어이없다'가 표준어"),
    (r"않하|않해|않함|않했", "안 하", "'아니'의 준말 '안'을 써야 함"),
    (r"있슴|없슴|했슴|였슴|었슴", "있음/없음/했음", "명사형은 '-음'으로 적음"),
    (r"꺼려하", "꺼리", "'꺼리다'가 기본형"),
    (r"서슴치", "서슴지", "'서슴다'의 활용은 '서슴지'"),
    (r"삼가하|삼가해", "삼가", "'삼가다'가 기본형"),
    (r"염두해", "염두에", "'염두에 두다'로 씀"),
    (r"가능한 (?=빨리|많이|자주|일찍|정확)", "가능한 한 ", "'가능한 한'으로 써야 함"),
    (r"뵈요", "봬요", "'뵈어요'의 준말은 '봬요'"),
    (r"어떻게든지|어떻해", "어떻게든/어떡해", "'어떡해'('어떻게 해'의 준말) 확인"),
    (r"년도", None, "단어 첫머리에서는 '연도', 숫자 뒤에서는 '년도'(2026년도) — 확인"),
    (r"계발|개발", None, "'계발'(재능·능력 등 잠재된 것을 일깨움)과 '개발'(새로 만들어 냄) 구분 확인"),
    (r"으로서|로서|으로써|로써", None, "'-로서'(자격)와 '-로써'(수단·도구) 구분 확인"),
    (r"부딪치|부딪히", None, "'부딪치다'(능동·강조)와 '부딪히다'(피동) 구분 확인"),
    (r"띄고|띠고|띄며|띠며|띈|띤", None, "'띄다'(눈에 보이다)와 '띠다'(성질·빛깔을 가지다) 구분 확인"),
    (r"맞추|맞히", None, "'맞히다'(정답을 맞힘)와 '맞추다'(서로 비교·조정) 구분 확인"),
    (r"가르치|가리키", None, "'가르치다'(지식 전달)와 '가리키다'(지목) 구분 확인"),
    (r"(?<=[가-힣])(?:던지|든지)(?![지거는며고려기])", None, "'-던지'(과거 회상)와 '-든지'(선택) 구분 확인"),
]

# 관찰 불가 서술어(수정 추천만)
UNOBSERVABLE = [
    (r"느끼[고며어었]|느낌|느낀(?! (?:바를|점을|점과|바와) (?:[가-힣]+ ){0,3}(?:발표|작성|기록|정리|공유))|느꼈", "내면의 감정 — 교사가 직접 볼 수 없음. 그 감정이 드러난 말·행동(예: 소감문에서 ~라고 밝힘, ~하는 모습을 보임)으로 바꾸기"),
    (r"깨닫|깨달", "내면의 인식 — '~을 설명함', '~의 차이를 비교하여 정리함'처럼 관찰된 수행으로 바꾸기"),
    (r"알게 되|알게 됨|알게 되었", "내면의 앎 — 그 앎이 드러난 결과물·발표 내용으로 바꾸기"),
    (r"생각하[게였며고]|생각함|생각을 가짐|생각했", "내면 사고 — 발표·글·토론에서 드러난 주장이나 근거로 바꾸기"),
    (r"다짐하|다짐함|결심|각오", "내면 의지 — 실제로 이어진 행동 변화로 바꾸기(학교 지침 K1: '다짐함.' 지양)"),
    (r"희망하|바라[며고는]|꿈꾸|(?<![가-힣])원하[며고는]", "내면 희망 — 진로 희망은 진로활동 항목에서 근거와 함께, 행동으로 드러난 탐색 과정으로 바꾸기"),
    (r"흥미를 (?:느끼|느낌|가지|가짐|갖)|관심을 (?:가지|가짐|가졌|갖)|좋아하|즐거워|즐기", "흥미·선호 — 흥미가 드러난 구체적 행동(추가 자료 탐색, 질문 등)으로 바꾸기"),
    (r"이해하게 됨|이해하게 되|이해함|이해했", "이해 여부 — 이해를 보여 준 수행(설명함, 적용하여 풀이함 등)으로 바꾸기(학교 지침 K1: '이해함.' 지양)"),
    (r"인식함|인식하[고며였]|인지함|인지하[고며였]|고민함|고민하[고며였]|내면화",
     "내면 인식 — 학교 지침 K1의 '셀프 생기부' 표현(인식함 등) — 작성함·발표함·기록함처럼 드러난 행동으로 바꾸기"),
    (r"뿌듯|보람|감동|자신감을 얻|성취감", "정서 상태 — 그 정서가 드러난 관찰 가능한 행동으로 바꾸기"),
    (r"(?<!열린 )마음(?!껏)|성품|인성이|심성", "내면 특성 — 그런 특성이 드러난 구체적 장면으로 보충하기"),
]

# 학생 관점(교사 관점 아님) — 수정 추천만
STUDENT_VIEW = [
    (r"(?<![가-힣])(?:나는|내가|나의|나와|저는|제가|저의|우리는|우리가)(?![가-힣])", "1인칭 주어 — 학생이 쓴 글(자기평가·소감문) 문장을 옮긴 것으로 보임. 교사가 관찰한 3인칭 서술로 바꾸기"),
    (r"싶[다어었은음]|싶다고", "학생의 바람을 학생 목소리로 서술 — '~하고자 ~함'처럼 교사가 본 행동으로 바꾸기"),
    (r"[가-힣]+(?:했다|였다|었다|았다|한다|된다|이다)(?=[.\s]|$)", "평서형 종결(~했다/~이다)은 학생 글(일기·소감문) 문체 — 교사 관찰 기록 문체(명사형 종결)로 바꾸기"),
    (r"(?:라고|다고|자고) (?:말함|밝힘|소감을|함\.)", "학생의 자기 진술에 기댄 서술 — 교사가 직접 확인한 행동 근거를 함께 쓰기"),
    (r"배웠|배우게 되|배울 수 있었", "학생 입장의 학습 소감 — 교사가 관찰한 수행 결과로 바꾸기"),
]

# 영역별 최대 글자 수(한글 기준) — R7_글자수 p162
LIMITS = [
    (r"행특|행동특성|종합의견", 300),
    (r"자유학기|진로탐색|주제선택|예술.?체육", 1000),
    (r"일상생활", 1000),
    (r"독서.*과목|과목.*독서", 250),
    (r"독서", 500),
    (r"봉사.*실적|활동내용", 50),
    (r"자율|자치|동아리|진로|창체|창의적", 500),
    (r"세특|세부능력|교과|과목|국어|영어|수학|과학|사회|역사|도덕|기술|가정|정보|음악|미술|체육|한문|중국어|일본어", 500),
]


def neis_bytes(s: str) -> int:
    """교육정보시스템 기준: 한글 3Byte, 영문·숫자·기호 1Byte, 엔터 1Byte."""
    return sum(1 if ord(c) < 128 else 3 for c in s.replace("\r\n", "\n"))


def area_limit(area: str):
    for pat, lim in LIMITS:
        if re.search(pat, area or ""):
            return lim
    return None


# ---------------------------------------------------------------------------
# 입력 읽기
# ---------------------------------------------------------------------------
COLS = {
    "반": ["반"],
    "번호": ["학번", "번호", "번"],
    "이름": ["이름", "성명", "학생"],
    "영역": ["영역", "항목", "과목", "구분"],
    "내용": ["내용", "문구", "특기사항", "의견", "세특", "본문", "기록"],
}


def map_header(header):
    m = {}
    for key, words in COLS.items():
        for i, h in enumerate(header):
            h = str(h or "").strip()
            if i in m.values():
                continue
            if any(w in h for w in words):
                m[key] = i
                break
    return m


def rows_to_records(rows):
    rows = [r for r in rows if any(str(c or "").strip() for c in r)]
    if not rows:
        return []
    m = map_header(rows[0])
    if "내용" not in m:
        # 머리글이 없으면 가장 긴 열을 내용으로
        widths = [sum(len(str(r[i] or "")) for r in rows if i < len(r)) for i in range(max(map(len, rows)))]
        m = {"내용": widths.index(max(widths))}
        body = rows
    else:
        body = rows[1:]
    recs = []
    for r in body:
        g = lambda k: str(r[m[k]]).strip() if k in m and m[k] < len(r) and r[m[k]] is not None else ""
        text = g("내용")
        if not text:
            continue
        ban, num = g("반"), g("번호")
        if not ban and re.fullmatch(r"\d{5}", num):
            ban = str(int(num[1:3]))
        recs.append({"반": ban, "번호": num, "이름": g("이름"), "영역": g("영역"), "text": text})
    return recs


def read_input(path: Path):
    suf = path.suffix.lower()
    if suf == ".json":  # parse_neis.py 등에서 만든 레코드 목록(limit·simkey·nosim·checks 지정 가능)
        return json.loads(path.read_text(encoding="utf-8"))
    if suf in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        recs = []
        for ws in wb.worksheets:
            recs += rows_to_records([list(r) for r in ws.iter_rows(values_only=True)])
        return recs
    if suf == ".csv":
        for enc in ("utf-8-sig", "cp949"):
            try:
                with open(path, encoding=enc, newline="") as f:
                    return rows_to_records(list(csv.reader(f)))
            except UnicodeDecodeError:
                continue
    text = path.read_text(encoding="utf-8")
    recs = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.strip().split("\n")
        head = lines[0].split("|")
        if len(head) == 4 and len(lines) > 1:
            ban, num, name, area = (h.strip() for h in head)
            body = "\n".join(lines[1:]).strip()
        else:
            ban = num = name = area = ""
            body = block.strip()
        recs.append({"반": ban, "번호": num, "이름": name, "영역": area, "text": body})
    return recs


# ---------------------------------------------------------------------------
# 검사기
# ---------------------------------------------------------------------------
SCHOOL_STYLE = [
    (r"[가-힣]*(?:었|았|였|했)음(?=\.)", "과거형 종결(~었음.) 지양 — 현재형(~함.)으로 쓰기", "K1 p1 (학교 지침)"),
    (r"[가-힣]+ 수 있음(?=\.)", "가능성 표현(~할 수 있음.) 지양 — 관찰된 사실로 쓰기", "K1 p1 (학교 지침)"),
]


def school_date_findings(text, kind):
    """창체 특기사항: 임원 임기·교외 활동 외에는 활동 날짜를 쓰지 않음(학교 지침)."""
    out = []
    if kind != "창체":
        return out
    for mm in re.finditer(r"\(\d{4}\.\d{2}\.\d{2}\.[^)]*\)", text):
        before = text[max(0, mm.start() - 25):mm.start()]
        if re.search(r"회장|부회장|임원|부장|자치회|위원", before):
            continue
        out.append({"cat": "기재요령", "ranges": [[mm.start(), mm.end()]], "auto": True, "check": True,
                    "reason": "임원 임기·교외 활동 외에는 특기사항에 활동 날짜를 쓰지 않음(교내 활동은 '활동명+개별적 특성'으로)",
                    "ref": "K1 p2, K2 p4 (학교 지침)"})
    return out


def club_entries(text):
    """동아리활동 특기사항을 부서별 항목으로 나눈다: [(머리 시작, 머리 끝, 본문 끝, 부서명)]"""
    heads = []
    i = 0
    while i < len(text):
        if text[i] == "(" and (i == 0 or text[i - 1] == "\n" or text[max(0, i - 2):i] == ". " or text[i - 1] == " " and text[i - 2] in ".)"):
            depth, j = 0, i
            while j < len(text):
                depth += text[j] == "("
                depth -= text[j] == ")"
                if depth == 0:
                    break
                j += 1
            name = text[i + 1:j]
            if not re.match(r"\d{4}\.", name):
                heads.append((i, j + 1, name))
            i = j + 1
            continue
        i += 1
    out = []
    for k, (a, b, name) in enumerate(heads):
        end = heads[k + 1][0] if k + 1 < len(heads) else len(text)
        while end > b and text[end - 1].isspace():
            end -= 1
        out.append((a, b, end, name))
    return out


def club_findings(text):
    out = []
    ref = "K2 p5-6 (학교 지침)"
    for a, b, end, name in club_entries(text):
        body = text[b:end].strip()
        bs = text.find(body, b) if body else b
        nb = neis_bytes(body)
        if "자율동아리" in name:
            club = name.split(":")[0].strip()
            if body and (body.endswith(".") or re.search(r"[함임됨음]\.?$", body)):
                out.append({"cat": "기재요령", "ranges": [[bs, bs + len(body)]], "auto": True,
                            "reason": "자율동아리는 동아리명과 필요시 소개(동아리명·공백 포함 30자 이내)만 입력 — '~동아리'로 끝나는 명사형으로, 문장형·마침표 불가(학생 활동 서술 불가)",
                            "ref": "10_창체 p79, K1 p2, " + ref})
            elif body and len(club) + 1 + len(body) > 30:
                out.append({"cat": "기재요령", "ranges": [[bs, bs + len(body)]], "auto": True,
                            "reason": f"자율동아리 소개는 동아리명·공백 포함 30자 이내(현재 {len(club) + 1 + len(body)}자)",
                            "ref": "10_창체 p79, " + ref})
        elif "방과후학교스포츠클럽" in name or "청소년단체" in name:
            if body:
                out.append({"cat": "기재요령", "ranges": [[bs, bs + len(body)]], "auto": True,
                            "reason": "정규교육과정 이외 학교스포츠클럽·청소년단체는 클럽(단체)명만 입력, 특기사항 입력 불가",
                            "ref": "10_창체 p79, " + ref})
        elif "학교스포츠클럽" in name:
            if nb > 300:
                out.append({"cat": "기재요령", "ranges": [[bs, bs + len(body)]], "auto": True,
                            "reason": f"정규교육과정 내 학교스포츠클럽 특기사항은 학기별 300Byte 이내(현재 {nb}Byte)", "ref": ref})
        else:
            if nb > 800:
                out.append({"cat": "기재요령", "ranges": [[bs, bs + len(body)]], "auto": True,
                            "reason": f"정규교육과정 내 동아리활동 특기사항은 800Byte 이내(현재 {nb}Byte)", "ref": ref})
    return out


def regex_findings(text, table, cat, has_fix=False):
    out = []
    for item in table:
        pat = item[0]
        for mm in re.finditer(pat, text):
            if mm.end() == mm.start():
                continue
            f = {"cat": cat, "ranges": [[mm.start(), mm.end()]], "auto": True}
            if has_fix:
                fix, why = item[1], item[2]
                f["reason"] = why
                if fix and "/" not in fix:
                    f["fix"] = fix
                elif fix:
                    f["reason"] += f" (바른 표기: {fix})"
                if fix is None:
                    f["check"] = True  # 문맥 확인 필요
            elif cat == "기재요령":
                f["reason"], f["ref"] = item[1], item[2]
                f["check"] = True
            else:
                f["reason"] = item[1]
            out.append(f)
    return out


def special_findings(text):
    out = []
    masked = SPECIAL_ALLOWED_CTX.sub(lambda m: "0" * len(m.group()), text)
    for mm in SPECIAL_RE.finditer(masked):
        s, e = mm.start(), mm.end()
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if text[s:e] == "·":  # 가운뎃점은 나열에 널리 쓰여 제외
            continue
        out.append({"cat": "기재요령", "ranges": [[s, e]], "auto": True, "check": True,
                    "reason": "서술형 항목에 특수문자·문단 구분 기호(번호) 입력 지양",
                    "ref": "03_총칙 p30"})
    return out


def english_findings(text):
    out = []
    for mm in re.finditer(r"[A-Za-z][A-Za-z0-9\-]*", text):
        w = mm.group()
        if w in EN_ALLOW or w.upper() in EN_ALLOW:
            continue
        out.append({"cat": "기재요령", "ranges": [[mm.start(), mm.end()]], "auto": True, "check": True,
                    "reason": "문자는 한글로 입력(영문은 외국인 성명·일반화된 명사·고유명사(도서명·저자명)·단위만 허용)",
                    "ref": "03_총칙 p28"})
    return out


def ending_findings(text, kiwi):
    """문장 끝이 명사형 어미(-ㅁ/-음/-기)나 명사로 끝나는지 확인."""
    out = []
    for sent in kiwi.split_into_sents(text):
        s, e = sent.start, sent.end
        frag = text[s:e].rstrip()
        core = frag.rstrip(".。 )\"'’”")
        if not core:
            continue
        last = core[-1]
        ok = False
        if "가" <= last <= "힣":
            jong = (ord(last) - 0xAC00) % 28
            ok = jong in (16, 10)  # ㅁ 받침(함·임·음·됨 등), ㄻ 받침(베풂·만듦·이끎 등)
        if not ok:
            toks = kiwi.tokenize(core)
            if toks and toks[-1].tag in ("ETN",):
                ok = True
        if not ok:
            ws = core.rfind(" ")
            out.append({"cat": "기재요령", "ranges": [[s + ws + 1, s + len(core)]], "auto": True, "check": True,
                        "reason": "서술형 문장은 명사형 어미(-함, -임, -음 등)로 종결",
                        "ref": "03_총칙 p30"})
        if not frag.endswith("."):
            pass
    return out


def spacing_findings(text, kiwi):
    """Kiwi 띄어쓰기 교정 결과와 원문을 비교해 다른 어절을 후보로 표시."""
    out = []
    fixed = kiwi.space(text, reset_whitespace=True)
    # 공백 제외 글자 기준 정렬
    def gaps(s):
        idx, sp = [], set()
        for ch in s:
            if ch.isspace():
                sp.add(len(idx))
            else:
                idx.append(ch)
        return "".join(idx), sp
    a, sa = gaps(text)
    b, sb = gaps(fixed)
    if a != b:
        return out
    # 원문에서 공백 제외 n번째 글자의 위치
    pos = [i for i, ch in enumerate(text) if not ch.isspace()]
    diffs = sorted(sa ^ sb)
    for k in diffs:
        if k == 0 or k >= len(pos):
            continue
        # 차이가 난 경계 앞뒤 어절을 범위로
        left = pos[k - 1]
        right = pos[k]
        s = left
        while s > 0 and not text[s - 1].isspace():
            s -= 1
        e = right + 1
        while e < len(text) and not text[e].isspace():
            e += 1
        seg = text[s:e]
        # 교정본에서 같은 범위
        nb_s = sum(1 for ch in text[:s] if not ch.isspace())
        nb_e = sum(1 for ch in text[:e] if not ch.isspace())
        bpos = [i for i, ch in enumerate(fixed) if not ch.isspace()]
        fseg = fixed[bpos[nb_s]: bpos[nb_e - 1] + 1]
        need = "띄어 써야" if k in sb else "붙여 써야"
        out.append({"cat": "띄어쓰기", "ranges": [[s, e]], "auto": True, "check": True,
                    "reason": f"'{text[left]}'와 '{text[right]}' 사이를 {need} 할 가능성", "fix": fseg})
    # 같은 어절 중복 제거
    seen, uniq = set(), []
    for f in out:
        key = tuple(f["ranges"][0])
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return uniq


def yul_findings(text):
    """'율/률': 모음·ㄴ 받침 뒤에는 '율', 그 밖의 받침 뒤에는 '률'(한글 맞춤법 제11항)."""
    out = []
    for mm in re.finditer(r"(?<=[가-힣])[율률]", text):
        prev = text[mm.start() - 1]
        jong = (ord(prev) - 0xAC00) % 28
        want = "율" if jong in (0, 4) else "률"
        if mm.group() != want:
            out.append({"cat": "맞춤법", "ranges": [[mm.start() - 1, mm.end()]], "auto": True, "check": True,
                        "reason": "모음·ㄴ 받침 뒤는 '율', 그 밖의 받침 뒤는 '률'(비율을 뜻할 때)",
                        "fix": prev + want})
    return out


SPACE_RULES = [
    (r"(?<=[가-힣])(간)(?=[의에을를이 ,.]|$)", r"(부원|학생|친구|친구들|모둠|조원|구성원|팀원|세대|국가|지역|남녀|상호|동료|부서|학급|계층|이웃|가족)$",
     "'간'(사이·관계)은 의존 명사라 띄어 씀"),
    (r"(?<=[가-힣])(시)(?=[에 ,]|$)", r"(발생|필요|사용|활동|진행|참여|발표|작업|실험|토론|경기|제작|작성|수행|이동|비상|위급|문제)$",
     "'-ㄹ 때'를 뜻하는 '시'는 의존 명사라 띄어 씀"),
    (r"(?<=[가-힣])(중)(?=[에이인 ,.]|$)", r"(진행|활동|수업|수행|참여|탐색|경기|토론|대화|발표|작업|실험|학습|연습|준비|이동|공부|운동)$",
     "'중'(무엇을 하는 동안)은 의존 명사라 띄어 씀"),
    (r"(?<=[가-힣])(등)(?=[을를이의에과 ,.]|$)", r"[가-힣]{2,}$", "'등'은 의존 명사라 앞말과 띄어 씀"),
]


def nnb_spacing_findings(text, kiwi):
    """확실한 띄어쓰기 오류만: 관형형 어미 바로 뒤에 붙은 의존 명사(할수, 하는것 등)와 자주 틀리는 의존 명사."""
    out = []
    toks = kiwi.tokenize(text)
    for a, b in zip(toks, toks[1:]):
        if b.tag == "NNB" and a.tag == "ETM" and b.start == a.start + a.len and b.form not in ("ㄹ", "ᆯ"):
            # 어절 범위
            s0 = text.rfind(" ", 0, b.start) + 1
            e0 = b.start + b.len
            while e0 < len(text) and not text[e0].isspace():
                e0 += 1
            seg = text[s0:e0]
            k = b.start - s0
            if k <= 0:
                continue
            out.append({"cat": "띄어쓰기", "ranges": [[s0, e0]], "auto": True, "check": True,
                        "reason": f"의존 명사 '{b.form}'은 앞말과 띄어 씀",
                        "fix": seg[:k] + " " + seg[k:]})
    for pat, prev_pat, why in SPACE_RULES:
        for mm in re.finditer(pat, text):
            s0 = text.rfind(" ", 0, mm.start()) + 1
            prev = text[s0:mm.start()]
            if not re.search(prev_pat, prev):
                continue
            e0 = mm.end()
            while e0 < len(text) and not text[e0].isspace() and text[e0] not in ",.":
                e0 += 1
            seg = text[s0:e0]
            out.append({"cat": "띄어쓰기", "ranges": [[s0, e0]], "auto": True, "check": True,
                        "reason": why, "fix": prev + " " + text[mm.start():e0]})
    seen, uniq = set(), []
    for f in out:
        key = tuple(f["ranges"][0])
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return uniq


def kiwi_typo_findings(text, kiwi):
    out = []
    for t in kiwi.tokenize(text, typos="basic"):
        if getattr(t, "typo_cost", 0) and t.typo_cost > 0:
            out.append({"cat": "맞춤법", "ranges": [[t.start, t.start + t.len]], "auto": True, "check": True,
                        "reason": f"형태소 분석기가 오타로 추정('{t.raw_form}'→'{t.form}')"})
    return out


# ---------------------------------------------------------------------------
# 유사도: 같은 반·같은 영역 학생끼리, 공백·문장부호 제외 글자 n-gram 기준
#   유사도(A→B) = A의 글자 중 B와 공통인 n글자 연속 구간에 덮이는 글자 비율
# ---------------------------------------------------------------------------
def norm_chars(text):
    keep = [(i, ch) for i, ch in enumerate(text) if ch.isalnum()]
    return "".join(ch for _, ch in keep), [i for i, _ in keep]


def coverage(a, b, n):
    if len(a) < n or len(b) < n:
        return 0.0, []
    grams = {b[i:i + n] for i in range(len(b) - n + 1)}
    cov = [False] * len(a)
    for i in range(len(a) - n + 1):
        if a[i:i + n] in grams:
            for j in range(i, i + n):
                cov[j] = True
    return sum(cov) / len(a), cov


def cov_to_ranges(cov, idx, text):
    """겹친 글자 구간을 원문 위치로 바꾸고, 어절 중간에서 시작·끝나는 자투리는 어절 경계로 다듬는다."""
    ranges, start = [], None
    for k, c in enumerate(cov + [False]):
        if c and start is None:
            start = k
        if not c and start is not None:
            ranges.append([idx[start], idx[k - 1] + 1])
            start = None
    out = []
    for s, e in ranges:
        if s > 0 and not text[s - 1].isspace():
            nxt = text.find(" ", s, e)
            s = nxt + 1 if nxt >= 0 else s
        if e < len(text) and text[e].isalnum():
            prv = text.rfind(" ", s, e)
            e = prv if prv > s else e
        while e > s and text[e - 1] in " .,":
            e -= 1
        if e > s:
            out.append([s, e])
    return out


def similarity(records, n, threshold):
    groups = {}
    for i, r in enumerate(records):
        if r.get("nosim"):
            r["sim_max"] = 0.0
            continue
        key = r.get("simkey") or f'{r["반"]}|{r["영역"]}'
        groups.setdefault((r["반"], key), []).append(i)
    matrix = []
    for (ban, area), members in groups.items():
        normed = {i: norm_chars(records[i]["text"]) for i in members}
        for i in members:
            best = []
            for j in members:
                if i == j:
                    continue
                ratio, cov = coverage(normed[i][0], normed[j][0], n)
                matrix.append({"반": ban, "영역": area, "from": i, "to": j, "ratio": round(ratio, 4)})
                if ratio > threshold:
                    best.append((ratio, j, cov))
            records[i]["sim_max"] = max((m["ratio"] for m in matrix if m["from"] == i), default=0.0)
            for ratio, j, cov in sorted(best, reverse=True):
                o = records[j]
                who = " ".join(x for x in (o["번호"], o["이름"]) if x) or f"#{j + 1}"
                records[i]["findings"].append({
                    "cat": "유사도", "ranges": cov_to_ranges(cov, normed[i][1], records[i]["text"]), "auto": True,
                    "reason": f"같은 반 {who} 학생 글과 {ratio * 100:.1f}% 겹침(기준 {threshold * 100:.0f}% 초과) — 보라색 구간을 학생 고유 활동 중심으로 다시 쓰기",
                    "with": j,
                })
    return matrix


def main():
    args = sys.argv[1:]
    if len(args) < 2:
        print(__doc__)
        sys.exit(1)
    n, th = 6, 0.25
    if "--ngram" in args:
        n = int(args[args.index("--ngram") + 1])
    if "--threshold" in args:
        th = float(args[args.index("--threshold") + 1])
    src, dst = Path(args[0]), Path(args[1])
    from kiwipiepy import Kiwi
    kiwi = Kiwi()
    records = read_input(src)
    for r in records:
        t = r["text"]
        r["chars"] = len(t)
        r["bytes"] = neis_bytes(t)
        if "limit" not in r:
            r["limit"] = area_limit(r["영역"])
        ck = set(r.get("checks") or ["banned", "special", "english", "ending", "spell", "spacing", "pred", "view"])
        f = []
        if r["limit"] and r["bytes"] > r["limit"] * 3:
            f.append({"cat": "기재요령", "ranges": [[0, len(t)]], "auto": True, "whole": True,
                      "reason": f"최대 글자 수 초과: {r['bytes']}Byte / 한도 {r['limit']}자({r['limit'] * 3}Byte)",
                      "ref": "R7_글자수 p162"})
        if r.get("영역") == "동아리활동":
            f += club_findings(t)
        if "banned" in ck:
            f += regex_findings(t, BANNED, "기재요령")
        if "special" in ck:
            f += special_findings(t)
        if "english" in ck:
            f += english_findings(t)
        if "ending" in ck:
            f += ending_findings(t, kiwi)
            for x in regex_findings(t, SCHOOL_STYLE, "기재요령"):
                f.append(x)
            f += school_date_findings(t, r.get("kind"))
        if "spell" in ck:
            f += regex_findings(t, SPELL, "맞춤법", has_fix=True)
            f += yul_findings(t)
            f += kiwi_typo_findings(t, kiwi)
        if "spacing" in ck:
            joins = [tuple(j) for j in r.get("joins", [])]
            for x in nnb_spacing_findings(t, kiwi) + (spacing_findings(t, kiwi) if "--kiwi-spacing" in sys.argv else []):
                s0, e0 = x["ranges"][0]
                # 쪽 넘김으로 이어 붙인 자리는 원래 띄어쓰기를 알 수 없으므로 후보에서 뺌
                if any(s0 <= a <= e0 for a, _ in joins):
                    continue
                f.append(x)
        if "pred" in ck:
            f += regex_findings(t, UNOBSERVABLE, "서술어추천")
        if "view" in ck:
            f += regex_findings(t, STUDENT_VIEW, "관점추천")
        r["findings"] = f
    matrix = similarity(records, n, th)
    out = {"meta": {"source": src.name, "ngram": n, "threshold": th,
                    "기준": "2026학년도 학교생활기록부 기재요령(중학교)"},
           "records": records, "similarity": matrix}
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    cnt = {}
    for r in records:
        for x in r["findings"]:
            cnt[x["cat"]] = cnt.get(x["cat"], 0) + 1
    print(f"학생(문구) {len(records)}건, 후보 {sum(cnt.values())}건: {cnt}")


if __name__ == "__main__":
    main()
