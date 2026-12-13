from __future__ import annotations

from datetime import datetime, timedelta, timezone
import difflib
import html as html_lib
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from flask import Flask, jsonify, request, send_from_directory, session

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "srs-board-secret-2026-default")
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _db_conn():
    if not DATABASE_URL:
        return None
    import psycopg
    conn = psycopg.connect(DATABASE_URL)
    return conn


def _init_db():
    if not DATABASE_URL:
        return
    try:
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS user_watchlists (
                        user_id TEXT NOT NULL,
                        ticker TEXT NOT NULL,
                        payload JSONB NOT NULL,
                        updated_at TIMESTAMPTZ DEFAULT NOW(),
                        PRIMARY KEY (user_id, ticker)
                    )
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS user_feedback (
                        id SERIAL PRIMARY KEY,
                        message TEXT NOT NULL,
                        created_at TIMESTAMPTZ DEFAULT NOW()
                    )
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS board_posts (
                        id SERIAL PRIMARY KEY,
                        author_key TEXT NOT NULL,
                        nickname TEXT NOT NULL,
                        title TEXT NOT NULL,
                        body TEXT NOT NULL,
                        created_at TIMESTAMPTZ DEFAULT NOW()
                    )
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS board_comments (
                        id SERIAL PRIMARY KEY,
                        post_id INTEGER NOT NULL REFERENCES board_posts(id) ON DELETE CASCADE,
                        author_key TEXT NOT NULL,
                        nickname TEXT NOT NULL,
                        body TEXT NOT NULL,
                        created_at TIMESTAMPTZ DEFAULT NOW()
                    )
                """)
            conn.commit()
    except Exception:
        pass


_init_db()

UA = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36"

# 29개 섹터별 주요 국장 대표 종목 (113종목 기본 등록)
UNIVERSE: list[dict[str, str]] = [
    # 반도체
    {"ticker": "005930", "name": "삼성전자", "sector": "반도체"},
    {"ticker": "000660", "name": "SK하이닉스", "sector": "반도체"},
    {"ticker": "042700", "name": "한미반도체", "sector": "반도체"},
    {"ticker": "058470", "name": "리노공업", "sector": "반도체"},
    # 건설
    {"ticker": "000720", "name": "현대건설", "sector": "건설"},
    {"ticker": "006360", "name": "GS건설", "sector": "건설"},
    {"ticker": "375500", "name": "DL이앤씨", "sector": "건설"},
    {"ticker": "028050", "name": "삼성E&A", "sector": "건설"},
    # 원전
    {"ticker": "034020", "name": "두산에너빌리티", "sector": "원전"},
    {"ticker": "052690", "name": "한전기술", "sector": "원전"},
    {"ticker": "051600", "name": "한전KPS", "sector": "원전"},
    {"ticker": "032820", "name": "우리기술", "sector": "원전"},
    # 자동차
    {"ticker": "005380", "name": "현대차", "sector": "자동차"},
    {"ticker": "000270", "name": "기아", "sector": "자동차"},
    {"ticker": "012330", "name": "현대모비스", "sector": "자동차"},
    {"ticker": "204320", "name": "HL만도", "sector": "자동차"},
    # 2차전지
    {"ticker": "373220", "name": "LG에너지솔루션", "sector": "2차전지"},
    {"ticker": "006400", "name": "삼성SDI", "sector": "2차전지"},
    {"ticker": "003670", "name": "포스코퓨처엠", "sector": "2차전지"},
    {"ticker": "247540", "name": "에코프로비엠", "sector": "2차전지"},
    # 로봇
    {"ticker": "277810", "name": "레인보우로보틱스", "sector": "로봇"},
    {"ticker": "454910", "name": "두산로보틱스", "sector": "로봇"},
    {"ticker": "108490", "name": "로보티즈", "sector": "로봇"},
    # 바이오
    {"ticker": "207940", "name": "삼성바이오로직스", "sector": "바이오"},
    {"ticker": "068270", "name": "셀트리온", "sector": "바이오"},
    {"ticker": "196170", "name": "알테오젠", "sector": "바이오"},
    {"ticker": "000100", "name": "유한양행", "sector": "바이오"},
    # 헬스케어,의료기기
    {"ticker": "214150", "name": "클래시스", "sector": "헬스케어,의료기기"},
    {"ticker": "214450", "name": "파마리서치", "sector": "헬스케어,의료기기"},
    {"ticker": "328130", "name": "루닛", "sector": "헬스케어,의료기기"},
    {"ticker": "145720", "name": "덴티움", "sector": "헬스케어,의료기기"},
    # 미디어
    {"ticker": "035760", "name": "CJ ENM", "sector": "미디어"},
    {"ticker": "253450", "name": "스튜디오드래곤", "sector": "미디어"},
    {"ticker": "036420", "name": "콘텐트리중앙", "sector": "미디어"},
    # 엔터
    {"ticker": "352820", "name": "하이브", "sector": "엔터"},
    {"ticker": "041510", "name": "에스엠", "sector": "엔터"},
    {"ticker": "035900", "name": "JYP Ent.", "sector": "엔터"},
    {"ticker": "122870", "name": "와이지엔터테인먼트", "sector": "엔터"},
    # 게임
    {"ticker": "259960", "name": "크래프톤", "sector": "게임"},
    {"ticker": "225570", "name": "넥슨게임즈", "sector": "게임"},
    {"ticker": "036570", "name": "엔씨소프트", "sector": "게임"},
    {"ticker": "251270", "name": "넷마블", "sector": "게임"},
    # 레저
    {"ticker": "034230", "name": "파라다이스", "sector": "레저"},
    {"ticker": "035250", "name": "강원랜드", "sector": "레저"},
    {"ticker": "039130", "name": "하나투어", "sector": "레저"},
    {"ticker": "114090", "name": "GKL", "sector": "레저"},
    # 조선
    {"ticker": "329180", "name": "HD현대중공업", "sector": "조선"},
    {"ticker": "042660", "name": "한화오션", "sector": "조선"},
    {"ticker": "010140", "name": "삼성중공업", "sector": "조선"},
    {"ticker": "009540", "name": "HD한국조선해양", "sector": "조선"},
    # 방산
    {"ticker": "012450", "name": "한화에어로스페이스", "sector": "방산"},
    {"ticker": "064350", "name": "현대로템", "sector": "방산"},
    {"ticker": "079550", "name": "LIG넥스원", "sector": "방산"},
    {"ticker": "047810", "name": "한국항공우주", "sector": "방산"},
    # 기계,전력기기
    {"ticker": "267260", "name": "HD현대일렉트릭", "sector": "기계,전력기기"},
    {"ticker": "298040", "name": "효성중공업", "sector": "기계,전력기기"},
    {"ticker": "010120", "name": "LS ELECTRIC", "sector": "기계,전력기기"},
    {"ticker": "241560", "name": "두산밥캣", "sector": "기계,전력기기"},
    # IT, 인터넷
    {"ticker": "035420", "name": "NAVER", "sector": "IT, 인터넷"},
    {"ticker": "035720", "name": "카카오", "sector": "IT, 인터넷"},
    {"ticker": "018260", "name": "삼성에스디에스", "sector": "IT, 인터넷"},
    {"ticker": "053800", "name": "안랩", "sector": "IT, 인터넷"},
    # 음식료
    {"ticker": "003230", "name": "삼양식품", "sector": "음식료"},
    {"ticker": "097950", "name": "CJ제일제당", "sector": "음식료"},
    {"ticker": "004370", "name": "농심", "sector": "음식료"},
    {"ticker": "271560", "name": "오리온", "sector": "음식료"},
    # 유통
    {"ticker": "139480", "name": "이마트", "sector": "유통"},
    {"ticker": "282330", "name": "BGF리테일", "sector": "유통"},
    {"ticker": "004170", "name": "신세계", "sector": "유통"},
    {"ticker": "069960", "name": "현대백화점", "sector": "유통"},
    # 의류
    {"ticker": "383220", "name": "F&F", "sector": "의류"},
    {"ticker": "111770", "name": "영원무역", "sector": "의류"},
    {"ticker": "020000", "name": "한섬", "sector": "의류"},
    {"ticker": "081660", "name": "미스토홀딩스", "sector": "의류"},
    # 통신
    {"ticker": "017670", "name": "SK텔레콤", "sector": "통신"},
    {"ticker": "030200", "name": "KT", "sector": "통신"},
    {"ticker": "032640", "name": "LG유플러스", "sector": "통신"},
    # 철강
    {"ticker": "005490", "name": "POSCO홀딩스", "sector": "철강"},
    {"ticker": "004020", "name": "현대제철", "sector": "철강"},
    {"ticker": "010130", "name": "고려아연", "sector": "철강"},
    {"ticker": "001430", "name": "세아베스틸지주", "sector": "철강"},
    # 지주
    {"ticker": "003550", "name": "LG", "sector": "지주"},
    {"ticker": "034730", "name": "SK", "sector": "지주"},
    {"ticker": "000880", "name": "한화", "sector": "지주"},
    {"ticker": "000150", "name": "두산", "sector": "지주"},
    # 운송
    {"ticker": "011200", "name": "HMM", "sector": "운송"},
    {"ticker": "003490", "name": "대한항공", "sector": "운송"},
    {"ticker": "000120", "name": "CJ대한통운", "sector": "운송"},
    {"ticker": "028670", "name": "팬오션", "sector": "운송"},
    # 유틸리티
    {"ticker": "015760", "name": "한국전력", "sector": "유틸리티"},
    {"ticker": "036460", "name": "한국가스공사", "sector": "유틸리티"},
    {"ticker": "004690", "name": "삼천리", "sector": "유틸리티"},
    # 상사
    {"ticker": "028260", "name": "삼성물산", "sector": "상사"},
    {"ticker": "047050", "name": "포스코인터내셔널", "sector": "상사"},
    {"ticker": "001120", "name": "LX인터내셔널", "sector": "상사"},
    # 화장품
    {"ticker": "090430", "name": "아모레퍼시픽", "sector": "화장품"},
    {"ticker": "051900", "name": "LG생활건강", "sector": "화장품"},
    {"ticker": "278470", "name": "에이피알", "sector": "화장품"},
    {"ticker": "257720", "name": "실리콘투", "sector": "화장품"},
    # 정유화학
    {"ticker": "051910", "name": "LG화학", "sector": "정유화학"},
    {"ticker": "010950", "name": "S-Oil", "sector": "정유화학"},
    {"ticker": "011780", "name": "금호석유화학", "sector": "정유화학"},
    {"ticker": "011170", "name": "롯데케미칼", "sector": "정유화학"},
    # 금융
    {"ticker": "105560", "name": "KB금융", "sector": "금융"},
    {"ticker": "055550", "name": "신한지주", "sector": "금융"},
    {"ticker": "086790", "name": "하나금융지주", "sector": "금융"},
    {"ticker": "138040", "name": "메리츠금융지주", "sector": "금융"},
    {"ticker": "032830", "name": "삼성생명", "sector": "금융"},
    {"ticker": "006800", "name": "미래에셋증권", "sector": "금융"},
    # 기타
    {"ticker": "033780", "name": "KT&G", "sector": "기타"},
    {"ticker": "066570", "name": "LG전자", "sector": "기타"},
    {"ticker": "009150", "name": "삼성전기", "sector": "기타"},
    {"ticker": "021240", "name": "코웨이", "sector": "기타"},
]

# 주주환원·상법개정 스크리닝 대표 후보군 (실제 지분율·재무·멀티플은 실시간 조회)
SHAREHOLDER_CANDIDATES: list[dict] = [
    {"ticker": "004170", "name": "신세계", "sector": "유통", "themes": ["증여·상속", "저PBR"], "catalyst": "2025 결산배당 확대 및 정용진·정유경 계열분리/승계 구도 속 저PBR 해소 압력"},
    {"ticker": "069960", "name": "현대백화점", "sector": "유통", "themes": ["증여·상속", "자사주소각", "저PBR"], "catalyst": "단일지주 체제 전환 후 자사주 소각·배당 확대 등 밸류업 공시 이행"},
    {"ticker": "028260", "name": "삼성물산", "sector": "상사", "themes": ["증여·상속", "자사주소각"], "catalyst": "보유 자사주 전량 소각 로드맵 및 삼성그룹 지배구조·상속세 재원 관련 배당 확대"},
    {"ticker": "078930", "name": "GS", "sector": "지주", "themes": ["증여·상속", "저PBR"], "catalyst": "주가누르기방지법(PBR 0.8x 미만) 관련 승계·배당 확대 수혜 후보 지주사"},
    {"ticker": "001800", "name": "오리온홀딩스", "sector": "음식료", "themes": ["증여·상속", "순현금여력", "저PBR"], "catalyst": "낮은 부채·현금성 자산 여력과 오너 3세 승계 구도 속 배당성향 상향 기대"},
    {"ticker": "002380", "name": "KCC", "sector": "정유화학", "themes": ["저PBR", "자사주소각"], "catalyst": "보유 자사주·상장지분 가치 대비 극단적 저PBR 및 행동주의·상법개정 수혜"},
    {"ticker": "010130", "name": "고려아연", "sector": "철강", "themes": ["경영권분쟁", "자사주소각"], "catalyst": "영풍·MBK와 경영권 분쟁 진행 중 · 자사주 소각 및 지배구조 표 대결 지속"},
    {"ticker": "000670", "name": "영풍", "sector": "철강", "themes": ["경영권분쟁", "저PBR"], "catalyst": "극저 PBR 구간 · 소수주주/행동주의 자사주 매입 및 자본환원 요구 지속"},
    {"ticker": "008930", "name": "한미사이언스", "sector": "바이오", "themes": ["경영권분쟁", "증여·상속"], "catalyst": "오너 일가 경영권 분쟁 및 상속세 재원 마련 이슈로 지배구조 개편 주목"},
    {"ticker": "000990", "name": "DB하이텍", "sector": "반도체", "themes": ["행동주의", "순현금여력", "저PBR"], "catalyst": "낮은 최대주주 지분율과 순현금·저부채 구조로 행동주의/주주환원 요구 빈번"},
    {"ticker": "111770", "name": "영원무역", "sector": "의류", "themes": ["순현금여력", "증여·상속", "저PBR"], "catalyst": "막대한 순현금·낮은 배당성향 · 2세 승계 완료 후 주주환원 여력 부각"},
    {"ticker": "005440", "name": "현대지에프홀딩스", "sector": "지주", "themes": ["순현금여력", "저PBR", "자사주소각"], "catalyst": "현대홈쇼핑 완전자회사 편입·순현금·저PBR 대표 지주사 · 배당·자사주 소각 기대"},
    {"ticker": "058470", "name": "리노공업", "sector": "반도체", "themes": ["증여·상속", "순현금여력"], "catalyst": "고수익·무차입 순현금 구조 · 창업주 고령화 및 승계 이슈 거론"},
    {"ticker": "402340", "name": "SK스퀘어", "sector": "지주", "themes": ["자사주소각", "저PBR"], "catalyst": "SK하이닉스 배당·NAV 할인율 축소를 위한 적극적 자사주 매입·소각"},
    {"ticker": "033780", "name": "KT&G", "sector": "기타", "themes": ["자사주소각", "행동주의"], "catalyst": "최대주주 지분 분산 구조 · 3차 상법 자사주 소각 및 배당 확대 대표주"},
    {"ticker": "021240", "name": "코웨이", "sector": "기타", "themes": ["행동주의", "자사주소각"], "catalyst": "얼라인파트너스 등 행동주의 주주제안 이력 · 주주환원율 상향 압력"},
    {"ticker": "035420", "name": "NAVER", "sector": "IT, 인터넷", "themes": ["지배구조", "순현금여력"], "catalyst": "창업자/최대주주 지분율 10% 미만 분산 지배구조 · 상법개정 주주권익 강화 민감"},
    {"ticker": "105560", "name": "KB금융", "sector": "금융", "themes": ["지배구조", "자사주소각"], "catalyst": "과점주주 분산 지배구조 · CET1 기반 자사주 매입·소각 및 배당성향 확대"},
]

_STOCK_CACHE: dict[str, tuple[float, dict]] = {}
_STAKE_CACHE: dict[str, tuple[float, float | None]] = {}
_HIGH52_CACHE: dict = {"ts": 0.0, "items": []}


def _fetch_one_high52(s: dict) -> dict:
    code = str(s.get("itemCode") or "").strip()
    name = str(s.get("stockName") or "").strip()
    market = "코스피" if str(s.get("sosok") or "0") == "0" else "코스닥"
    price_str = str(s.get("closePrice") or "-")
    px = _to_float(price_str)
    chg = str(s.get("compareToPreviousClosePrice") or "0")
    ratio = str(s.get("fluctuationsRatio") or "0.00")
    direction = (s.get("compareToPreviousPrice") or {}).get("name") or "UNCHANGED"

    sector = "기타"
    supply_5d = {"retail": 0, "foreign": 0, "inst": 0}
    supply_tag = "수급 확인중"
    returns = {"d1": _to_float(ratio), "w1": None, "m1": None, "m3": None, "y1": None}
    issues: list[str] = []
    report_titles: list[str] = []
    news_pairs: list[tuple[str, str]] = []

    def _get_integ():
        nonlocal sector, supply_5d, supply_tag
        try:
            d = _get_json(f"https://m.stock.naver.com/api/stock/{code}/integration")
            sec = d.get("industryCodeName") or ""
            if not sec:
                try:
                    w_html = _get_text(f"https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx?cmp_cd={code}")
                    wm = re.search(r"WICS\s*:\s*([^<\n\r]+)", w_html)
                    if wm:
                        sec = wm.group(1).strip()
                except Exception:
                    pass
            if sec and sec not in ("코스피", "코스닥"):
                sector = str(sec).strip()
            for r in (d.get("researches") or [])[:3]:
                rt = str(r.get("tit") or "").strip()
                if rt:
                    report_titles.append(rt)
            deals = (d.get("dealTrendInfos") or [])[:5]
            if deals:
                r5 = sum(int(_to_float(x.get("individualPureBuyQuant")) or 0) for x in deals)
                f5 = sum(int(_to_float(x.get("foreignerPureBuyQuant")) or 0) for x in deals)
                i5 = sum(int(_to_float(x.get("organPureBuyQuant")) or 0) for x in deals)
                supply_5d = {"retail": r5, "foreign": f5, "inst": i5}
                if f5 > 0 and i5 > 0:
                    supply_tag = "외국인·기관 쌍끌이"
                elif f5 > 0 and f5 >= i5:
                    supply_tag = "외국인 주도"
                elif i5 > 0:
                    supply_tag = "기관 주도"
                elif r5 > 0:
                    supply_tag = "개인 순매수"
                else:
                    supply_tag = "혼조세"
        except Exception:
            pass

    def _get_returns():
        try:
            now_dt = datetime.now()
            st = (now_dt - timedelta(days=400)).strftime("%Y%m%d0000")
            ed = (now_dt + timedelta(days=2)).strftime("%Y%m%d2359")
            candles = _get_json(f"https://api.stock.naver.com/chart/domestic/item/{code}/day?startDateTime={st}&endDateTime={ed}")
            if not isinstance(candles, list) or not candles or not px:
                return
            closes = [float(c["closePrice"]) for c in candles if c.get("closePrice") is not None]
            n = len(closes)
            def _pct(back: int):
                if n > back and closes[-1 - back] > 0:
                    return round((px - closes[-1 - back]) / closes[-1 - back] * 100.0, 2)
                return None
            returns["w1"] = _pct(5)
            returns["m1"] = _pct(20)
            returns["m3"] = _pct(60)
            returns["y1"] = _pct(min(240, n - 1)) if n > 120 else None
        except Exception:
            pass

    def _get_news():
        try:
            import html as _html
            raw = _get_json(f"https://m.stock.naver.com/api/news/stock/{code}?page=1&pageSize=12")
            items_n = raw if isinstance(raw, list) else (raw.get("items") or [])
            seen_t = set()
            for grp in items_n:
                sub = grp.get("items") if isinstance(grp, dict) and "items" in grp else [grp]
                for it in sub:
                    t = _html.unescape(str(it.get("titleFull") or it.get("title") or "")).strip()
                    b = _html.unescape(str(it.get("body") or "")).strip()
                    if not t or t in seen_t:
                        continue
                    seen_t.add(t)
                    if name and (name in t or name in b):
                        news_pairs.append((t, b))
                    elif len(news_pairs) < 4:
                        news_pairs.append((t, b))
                    if len(news_pairs) >= 6:
                        return
        except Exception:
            pass

    with ThreadPoolExecutor(max_workers=3) as ex:
        f1 = ex.submit(_get_integ)
        f2 = ex.submit(_get_returns)
        f3 = ex.submit(_get_news)
        f1.result()
        f2.result()
        f3.result()

    # Synthesize 1-line reason from news + reports + supply + momentum
    blob = " ".join(report_titles + [f"{t} {b}" for t, b in news_pairs])
    themes = [
        (["휴머노이드", "로봇", "액추에이터"], "휴머노이드·로봇 부품 수혜 기대"),
        (["AI", "인공지능", "반도체", "HBM", "데이터센터"], "AI·반도체/SW 업황 모멘텀"),
        (["사이버", "보안", "해킹", "방산", "K-방산"], "보안·방산 수요 확대 기대"),
        (["수주", "계약", "공급계약", "납품"], "대규모 수주·공급계약 모멘텀"),
        (["실적", "영업이익", "어닝", "흑자전환", "사상 최대"], "실적 성장·수익성 개선 기대"),
        (["임상", "기술이전", "신약", "FDA", "허가"], "신약 임상·기술수출 모멘텀"),
        (["자사주", "배당", "주주환원", "밸류업", "인수", "매각", "공개매수"], "지배구조·주주환원 이슈 부각"),
        (["목표가", "리포트", "투자의견"], "증권가 목표가·실적 눈높이 상향"),
        (["수출", "운임", "선박", "물류", "해운"], "글로벌 수출·운임 상승 수혜"),
    ]
    matched = [desc for kws, desc in themes if any(k in blob for k in kws)]
    if report_titles and not matched:
        matched.append(f"증권가 리포트('{report_titles[0][:24]}') 관심")
    elif not matched and news_pairs:
        clean_t = re.sub(r"\[[^\]]+\]", "", news_pairs[0][0]).strip()
        matched.append(clean_t[:38] + ("…" if len(clean_t) > 38 else ""))
    if not matched:
        matched.append(f"{sector} 업종 강세 속 추세적 신고가 돌파")

    sup_tail = f"{supply_tag} 유입" if supply_tag in ("외국인·기관 쌍끌이", "외국인 주도", "기관 주도") else ""
    m1v = returns.get("m1")
    mom_tail = f"(1개월 +{m1v:.0f}%)" if (m1v is not None and m1v >= 20) else ""
    summary = " + ".join(matched[:2])
    if sup_tail:
        summary += f", {sup_tail}"
    if mom_tail:
        summary += f" {mom_tail}"
    issues = [summary.strip()]

    return {
        "ticker": code,
        "name": name,
        "market": market,
        "sector": sector,
        "price": price_str,
        "change": chg,
        "ratio": ratio,
        "direction": direction,
        "returns": returns,
        "supply5d": supply_5d,
        "supplyTag": supply_tag,
        "issues": issues,
    }


@app.get("/api/high52")
def api_high52():
    force = request.args.get("force") == "1"
    now = time.time()
    if not force and _HIGH52_CACHE["items"] and (now - _HIGH52_CACHE["ts"]) < 300:
        return jsonify({"items": _HIGH52_CACHE["items"], "cached": True})
    raw_stocks = []
    seen_codes = set()
    urls = [
        "https://m.stock.naver.com/api/stocks/high52week/KOSPI?page=1&pageSize=50",
        "https://m.stock.naver.com/api/stocks/high52week/KOSPI?page=2&pageSize=50",
        "https://m.stock.naver.com/api/stocks/high52week/KOSPI?page=3&pageSize=50",
        "https://m.stock.naver.com/api/stocks/high52week/KOSDAQ?page=1&pageSize=50",
        "https://m.stock.naver.com/api/stocks/high52week/KOSDAQ?page=2&pageSize=50",
    ]
    def _fetch_list(u: str):
        try:
            return (_get_json(u).get("stocks") or [])
        except Exception:
            return []
    with ThreadPoolExecutor(max_workers=5) as ex:
        for lst in ex.map(_fetch_list, urls):
            for s in lst:
                if s.get("stockEndType") != "stock":
                    continue
                nm = str(s.get("stockName") or "")
                cd = str(s.get("itemCode") or "")
                if not cd or cd in seen_codes or "스팩" in nm or "클래스" in nm:
                    continue
                seen_codes.add(cd)
                raw_stocks.append(s)
    raw_stocks = raw_stocks[:24]
    with ThreadPoolExecutor(max_workers=8) as ex:
        items = list(ex.map(_fetch_one_high52, raw_stocks))
    items.sort(key=lambda x: _to_float(x.get("ratio")) or -999, reverse=True)
    _HIGH52_CACHE["ts"] = now
    _HIGH52_CACHE["items"] = items
    return jsonify({"items": items, "cached": False})
_CACHE_TTL = 60.0
_STAKE_TTL = 1800.0


def _get_json(url: str, timeout: float = 6.0):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://m.stock.naver.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _get_text(url: str, timeout: float = 6.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.naver.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        for enc in ("utf-8", "euc-kr", "cp949"):
            try:
                return raw.decode(enc)
            except Exception:
                continue
        return raw.decode("utf-8", errors="ignore")


def _to_float(val):
    if val is None:
        return None
    s = str(val).replace(",", "").replace("%", "").replace("배", "").replace("원", "").strip()
    if not s or s in ("-", "N/A"):
        return None
    try:
        return float(s)
    except Exception:
        return None


def fetch_stock_bundle(code: str) -> dict:
    code = str(code).strip().upper()
    now = time.time()
    cached = _STOCK_CACHE.get(code)
    if cached and (now - cached[0]) < _CACHE_TTL:
        return cached[1]

    out = {"code": code, "ok": False}
    try:
        basic = _get_json(f"https://m.stock.naver.com/api/stock/{code}/basic")
        integ = _get_json(f"https://m.stock.naver.com/api/stock/{code}/integration")
        fin = _get_json(f"https://m.stock.naver.com/api/stock/{code}/finance/annual")

        infos = {row.get("code"): row.get("value") for row in (integ.get("totalInfos") or [])}
        fi = fin.get("financeInfo") or {}
        cols = fi.get("trTitleList") or []
        actual_cols = [c for c in cols if c.get("isConsensus") == "N"]
        latest_col = actual_cols[-1] if actual_cols else (cols[-1] if cols else None)
        prev_col = actual_cols[-2] if len(actual_cols) >= 2 else None

        row_map = {}
        for r in (fi.get("rowList") or []):
            row_map[r.get("title")] = r.get("columns") or {}

        def _fin_val(title: str, col_obj):
            if not col_obj:
                return None
            k = col_obj.get("key")
            return ((row_map.get(title) or {}).get(k) or {}).get("value")

        rev_now = _to_float(_fin_val("매출액", latest_col))
        rev_prev = _to_float(_fin_val("매출액", prev_col))
        rev_growth = None
        if rev_now is not None and rev_prev not in (None, 0):
            rev_growth = round((rev_now - rev_prev) / abs(rev_prev) * 100, 1)

        opm = _fin_val("영업이익률", latest_col)
        roe = _fin_val("ROE", latest_col)
        payout = _fin_val("배당성향", latest_col)
        if payout in (None, "-", "N/A"):
            dps_v = _to_float(_fin_val("주당배당금", latest_col)) or _to_float(infos.get("dividend"))
            eps_v = _to_float(_fin_val("EPS", latest_col)) or _to_float(infos.get("eps"))
            if dps_v is not None and eps_v is not None and eps_v > 0:
                payout = round(dps_v / eps_v * 100, 1)
        debt_ratio = _fin_val("부채비율", latest_col)
        quick_ratio = _fin_val("당좌비율", latest_col)
        reserve_ratio = _fin_val("유보율", latest_col)
        per_fin = _fin_val("PER", latest_col)
        pbr_fin = _fin_val("PBR", latest_col)

        # 개인·외국인·기관 수급 (dealTrendInfos)
        trends = integ.get("dealTrendInfos") or []
        latest_trend = trends[0] if trends else {}
        supply = {
            "date": latest_trend.get("bizdate", ""),
            "individual": latest_trend.get("individualPureBuyQuant", "-"),
            "foreigner": latest_trend.get("foreignerPureBuyQuant", "-"),
            "organ": latest_trend.get("organPureBuyQuant", "-"),
            "history": [
                {
                    "date": t.get("bizdate", ""),
                    "individual": t.get("individualPureBuyQuant", "-"),
                    "foreigner": t.get("foreignerPureBuyQuant", "-"),
                    "organ": t.get("organPureBuyQuant", "-"),
                }
                for t in trends[:5]
            ],
        }

        ev_ebitda = "-"
        try:
            wr_html = _get_text(f"https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx?cmp_cd={code}")
            m_ev = re.search(r"EV/EBITDA\s*</t[dh]>\s*<td[^>]*>\s*([0-9.,-]+)", wr_html, re.I)
            if m_ev and m_ev.group(1).strip() not in ("", "-", "N/A"):
                ev_ebitda = f"{m_ev.group(1).strip()}배"
        except Exception:
            pass

        out = {
            "ok": True,
            "code": code,
            "name": basic.get("stockName") or code,
            "market": (basic.get("stockExchangeType") or {}).get("name") or "",
            "status": (basic.get("marketStatus") or ""),
            "price": basic.get("closePrice") or "-",
            "comparePrice": basic.get("compareToPreviousClosePrice") or "0",
            "fluctuation": basic.get("fluctuationsRatio") or "0.00",
            "direction": (basic.get("compareToPreviousPrice") or {}).get("name") or "UNCHANGED",
            "prevClose": infos.get("lastClosePrice") or "-",
            "marketCap": infos.get("marketValue") or "-",
            "per": infos.get("per") or (f"{per_fin}배" if per_fin else "-"),
            "cnsPer": infos.get("cnsPer") or "-",
            "pbr": infos.get("pbr") or (f"{pbr_fin}배" if pbr_fin else "-"),
            "dividendYield": infos.get("dividendYieldRatio") or "-",
            "evEbitda": ev_ebitda,
            "foreignRate": infos.get("foreignRate") or "-",
            "roe": f"{roe}%" if roe not in (None, "-", "N/A") else "-",
            "opm": f"{opm}%" if opm not in (None, "-", "N/A") else "-",
            "revGrowth": f"{rev_growth:+.1f}%" if rev_growth is not None else "-",
            "payout": f"{payout}%" if payout not in (None, "-", "N/A") else "-",
            "debtRatio": f"{debt_ratio}%" if debt_ratio not in (None, "-", "N/A") else "-",
            "quickRatio": f"{quick_ratio}%" if quick_ratio not in (None, "-", "N/A") else "-",
            "reserveRatio": f"{reserve_ratio}%" if reserve_ratio not in (None, "-", "N/A") else "-",
            "finPeriod": (latest_col or {}).get("title") or "",
            "supply": supply,
        }
        _STOCK_CACHE[code] = (now, out)
    except Exception as e:
        out["error"] = str(e)
    return out


def fetch_macro_bundle() -> list[dict]:
    items = []

    def _add_index(key: str, label: str, url: str, unit: str = ""):
        try:
            d = _get_json(url)
            items.append({
                "key": key,
                "label": label,
                "value": d.get("closePrice") or "-",
                "change": d.get("compareToPreviousClosePrice") or "0",
                "ratio": d.get("fluctuationsRatio") or "0.00",
                "direction": (d.get("compareToPreviousPrice") or {}).get("name") or "UNCHANGED",
                "unit": unit,
            })
        except Exception:
            items.append({"key": key, "label": label, "value": "-", "change": "0", "ratio": "0.00", "direction": "UNCHANGED", "unit": unit})

    def _add_mkt(key: str, label: str, url: str, unit: str = ""):
        try:
            raw = _get_json(url)
            d = raw.get("result") or raw
            items.append({
                "key": key,
                "label": label,
                "value": d.get("closePrice") or "-",
                "change": d.get("fluctuations") or "0",
                "ratio": d.get("fluctuationsRatio") or "0.00",
                "direction": (d.get("fluctuationsType") or {}).get("name") or "UNCHANGED",
                "unit": unit,
            })
        except Exception:
            items.append({"key": key, "label": label, "value": "-", "change": "0", "ratio": "0.00", "direction": "UNCHANGED", "unit": unit})

    def _add_upbit_btc(key: str, label: str, sym: str, unit: str = "원"):
        try:
            d = _get_json(f"https://api.upbit.com/v1/ticker?markets={sym}")[0]
            px = float(d.get("trade_price") or 0)
            chg = float(d.get("signed_change_price") or 0)
            rate = float(d.get("signed_change_rate") or 0) * 100.0
            direction = "RISING" if chg > 0 else ("FALLING" if chg < 0 else "UNCHANGED")
            items.append({
                "key": key,
                "label": label,
                "value": f"{int(round(px)):,}",
                "change": f"{int(round(abs(chg))):,}",
                "ratio": f"{rate:.2f}",
                "direction": direction,
                "unit": unit,
            })
        except Exception:
            items.append({"key": key, "label": label, "value": "-", "change": "0", "ratio": "0.00", "direction": "UNCHANGED", "unit": unit})

    tasks = [
        ("kospi", "코스피", "https://m.stock.naver.com/api/index/KOSPI/basic", "", _add_index),
        ("kosdaq", "코스닥", "https://m.stock.naver.com/api/index/KOSDAQ/basic", "", _add_index),
        ("sp500", "S&P 500", "https://api.stock.naver.com/index/.INX/basic", "", _add_index),
        ("nasdaq", "나스닥", "https://api.stock.naver.com/index/.IXIC/basic", "", _add_index),
        ("sox", "필라델피아 반도체", "https://api.stock.naver.com/index/.SOX/basic", "", _add_index),
        ("us10y", "미국 10년물 국채", "https://m.stock.naver.com/front-api/marketIndex/productDetail?category=bond&reutersCode=US10YT=RR", "%", _add_mkt),
        ("usdkrw", "원/달러 환율", "https://m.stock.naver.com/front-api/marketIndex/productDetail?category=exchange&reutersCode=FX_USDKRW", "원", _add_mkt),
        ("wti", "WTI 유가", "https://m.stock.naver.com/front-api/marketIndex/productDetail?category=energy&reutersCode=CLcv1", "$", _add_mkt),
        ("gold", "국제 금", "https://m.stock.naver.com/front-api/marketIndex/productDetail?category=metals&reutersCode=GCcv1", "$", _add_mkt),
        ("btc", "비트코인", "KRW-BTC", "원", _add_upbit_btc),
    ]
    with ThreadPoolExecutor(max_workers=10) as ex:
        for t in tasks:
            ex.submit(t[4], t[0], t[1], t[2], t[3])
    order = {t[0]: idx for idx, t in enumerate(tasks)}
    items.sort(key=lambda x: order.get(x["key"], 99))
    return items


@app.get("/api/load")
def api_load():
    macro = fetch_macro_bundle()
    # Initial fast batch: top 12 flagship stocks across sectors
    init_codes = [item["ticker"] for item in UNIVERSE[:12]]
    quotes = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(fetch_stock_bundle, c): c for c in init_codes}
        for f in as_completed(futs):
            res = f.result()
            quotes[res["code"]] = res
    return jsonify({"macro": macro, "calendar": _fetch_live_calendar(), "universe": UNIVERSE, "quotes": quotes})


@app.get("/api/quotes")
def api_quotes():
    codes_raw = request.args.get("codes", "")
    codes = [c.strip().upper() for c in codes_raw.split(",") if c.strip()][:28]
    if not codes:
        return jsonify({"quotes": {}})
    quotes = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(fetch_stock_bundle, c): c for c in codes}
        for f in as_completed(futs):
            res = f.result()
            quotes[res["code"]] = res
    return jsonify({"quotes": quotes})


def fetch_major_stake(code: str) -> float | None:
    code = str(code).strip().upper()
    now = time.time()
    cached = _STAKE_CACHE.get(code)
    if cached and (now - cached[0]) < _STAKE_TTL:
        return cached[1]
    stake = None
    try:
        html = _get_text(f"https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx?cmp_cd={code}", timeout=6.0)
        m = re.search(r"최대주주등[^<]*<[^>]*>.*?([0-9]+\.[0-9]+)", html, re.S)
        if m:
            stake = float(m.group(1))
    except Exception:
        pass
    _STAKE_CACHE[code] = (now, stake)
    return stake


@app.get("/api/shareholder")
def api_shareholder():
    extra = (request.args.get("extra") or "").strip()
    extra_codes = [c.strip().upper() for c in extra.split(",") if c.strip()]
    items = [dict(x) for x in SHAREHOLDER_CANDIDATES]
    seen_codes = {x["ticker"] for x in items}
    for ec in extra_codes:
        if ec not in seen_codes:
            items.append({"ticker": ec, "name": ec, "sector": "직접추가", "themes": ["직접추가"], "catalyst": "사용자가 추가한 주주환원 스크리닝 종목"})
            seen_codes.add(ec)

    def _enrich(item: dict) -> dict:
        code = item["ticker"]
        q = fetch_stock_bundle(code)
        stake = fetch_major_stake(code)
        return {
            **item,
            "name": q.get("name") or item["name"],
            "quote": q,
            "majorStake": stake,
        }

    results = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(_enrich, it) for it in items]
        for f in as_completed(futs):
            results.append(f.result())

    order = {it["ticker"]: idx for idx, it in enumerate(items)}
    results.sort(key=lambda x: order.get(x["ticker"], 999))
    return jsonify({"items": results})


_CAL_CACHE: dict = {"ts": 0.0, "data": []}


_COUNTRY_KO = {"US": "미국", "CN": "중국", "JP": "일본", "EU": "유로존", "KR": "한국"}
_MACRO_TERMS = [
    ("Consumer Price Index ex Food & Energy", "근원 소비자물가지수(Core CPI)"),
    ("Consumer Price Index", "소비자물가지수(CPI)"),
    ("Producer Price Index ex Food & Energy", "근원 생산자물가지수(Core PPI)"),
    ("Producer Price Index", "생산자물가지수(PPI)"),
    ("Core Personal Consumption Expenditures", "근원 PCE 물가지수"),
    ("Personal Consumption Expenditures", "PCE 물가지수"),
    ("Initial Jobless Claims", "신규 실업수당 청구건수"),
    ("Continuing Jobless Claims", "연속 실업수당 청구건수"),
    ("Nonfarm Payrolls", "비농업 부문 고용지표"),
    ("Nonfarm Productivity", "비농업 노동생산성"),
    ("ADP Employment Change 4-week average", "ADP 주간 민간고용 4주 평균"),
    ("ADP Employment Change", "ADP 민간고용 변화"),
    ("Unemployment Rate", "실업률"),
    ("Interest Rate Projections - Longer", "연준 장기 금리 전망(점도표)"),
    ("Interest Rate Projections - 1st year", "연준 1년 뒤 금리 전망"),
    ("Interest Rate Projections - 2nd year", "연준 2년 뒤 금리 전망"),
    ("Interest Rate Projections - Current", "연준 올해 금리 전망"),
    ("Interest Rate Projections", "연준 금리 전망(점도표)"),
    ("Fed Interest Rate Decision", "연준 기준금리 결정"),
    ("FOMC Press Conference", "FOMC 기자회견"),
    ("Retail Sales", "소매판매"),
    ("Industrial Production", "산업생산"),
    ("Trade Balance", "무역수지"),
    ("Exports", "수출"),
    ("Imports", "수입"),
    ("Gross Domestic Product", "국내총생산(GDP)"),
    ("GDP", "국내총생산(GDP)"),
    ("Michigan Consumer Sentiment", "미시간대 소비자심리지수"),
    ("Durable Goods Orders", "내구재 주문"),
    ("Factory Orders", "공장수주"),
    ("Building Permits", "건축허가"),
    ("Housing Starts", "주택착공건수"),
    ("Existing Home Sales", "기존주택판매"),
    ("New Home Sales", "신규주택판매"),
    ("Monthly Budget Statement", "월간 재정수지"),
    ("Tankan Large Manufacturing", "단칸 대형제조업 지수"),
]


def _ko_macro_title(name: str) -> str:
    s = (name or "").strip()
    for en, ko in _MACRO_TERMS:
        if en in s:
            s = s.replace(en, ko)
    s = s.replace("(YoY)", "(전년비)").replace("(MoM)", "(전월비)").replace("(QoQ)", "(전분기비)")
    return s


def _fetch_live_calendar() -> list[dict]:
    now_t = time.time()
    if _CAL_CACHE["data"] and (now_t - _CAL_CACHE["ts"]) < 120:
        return _CAL_CACHE["data"]
    out: list[dict] = []
    try:
        now_dt = datetime.now()
        start_iso = (now_dt - timedelta(days=2)).strftime("%Y-%m-%dT00:00:00Z")
        end_iso = (now_dt + timedelta(days=5)).strftime("%Y-%m-%dT23:59:59Z")
        url = (
            f"https://calendar-api.fxstreet.com/en/api/v1/eventDates/{start_iso}/{end_iso}"
            "?&volatilities=HIGH&volatilities=MEDIUM&countries=US&countries=EU&countries=JP&countries=CN&countries=KR"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.fxstreet.com/"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        for x in (raw or []):
            du = x.get("dateUtc") or ""
            try:
                dt_kst = datetime.fromisoformat(du.replace("Z", "+00:00")) + timedelta(hours=9)
                date_str = dt_kst.strftime("%m-%d %H:%M")
                is_past = dt_kst.replace(tzinfo=None) <= now_dt
            except Exception:
                date_str = du[:16].replace("T", " ")
                is_past = False
            unit = x.get("unit") or ""
            if unit == "%":
                fmt = lambda v: f"{v}%" if v is not None else ""
            elif unit == "$":
                fmt = lambda v: f"${v}" if v is not None else ""
            else:
                fmt = lambda v: f"{v}" if v is not None else ""
            out.append({
                "date": date_str,
                "country": _COUNTRY_KO.get(x.get("countryCode") or "", x.get("countryCode") or ""),
                "impact": "High" if x.get("volatility") == "HIGH" else "Medium",
                "title": _ko_macro_title(x.get("name") or ""),
                "actual": fmt(x.get("actual")),
                "forecast": fmt(x.get("consensus")),
                "previous": fmt(x.get("previous")),
                "isPast": is_past,
            })
        out.sort(key=lambda r: (0 if r["actual"] else 1, r["date"]), reverse=False)
        # Keep most recent released + upcoming high-impact items
        released = [r for r in out if r["actual"]][-10:][::-1]
        upcoming = [r for r in out if not r["actual"] and not r["isPast"]][:8]
        out = released + upcoming
        if out:
            _CAL_CACHE["ts"] = now_t
            _CAL_CACHE["data"] = out
    except Exception:
        pass
    return out or _CAL_CACHE["data"]


_HEATMAP_CACHE = {"KOSPI": {"ts": 0, "items": []}, "KOSDAQ": {"ts": 0, "items": []}}


@app.get("/api/market-heatmap")
def api_market_heatmap():
    market = (request.args.get("market") or "KOSPI").strip().upper()
    if market not in ("KOSPI", "KOSDAQ"):
        market = "KOSPI"
    now = time.time()
    cache = _HEATMAP_CACHE.get(market)
    if cache and cache["items"] and (now - cache["ts"] < 45):
        return jsonify({"market": market, "items": cache["items"]})

    try:
        url = f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page=1&pageSize=80"
        raw = _get_json(url) or {}
        stocks = raw.get("stocks") or []
        items = []
        for s in stocks:
            if (s.get("stockEndType") or "").lower() != "stock":
                continue
            code = s.get("itemCode")
            name = s.get("stockName")
            mv = _to_float(str(s.get("marketValue") or "").replace(",", "")) or 0
            ratio = _to_float(str(s.get("fluctuationsRatio") or "").replace(",", "")) or 0
            price = s.get("closePrice") or ""
            if code and name and mv > 0:
                items.append({
                    "code": code,
                    "name": name,
                    "marketValue": mv,
                    "ratio": ratio,
                    "price": price
                })
        if items:
            _HEATMAP_CACHE[market] = {"ts": now, "items": items}
        return jsonify({"market": market, "items": items or (cache["items"] if cache else [])})
    except Exception as e:
        if cache and cache["items"]:
            return jsonify({"market": market, "items": cache["items"]})
        return jsonify({"market": market, "items": [], "error": str(e)})


@app.get("/api/macro")
def api_macro():
    return jsonify({"macro": fetch_macro_bundle(), "calendar": _fetch_live_calendar()})


@app.get("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"items": []})
    try:
        url = "https://ac.stock.naver.com/ac?q=" + urllib.parse.quote(q) + "&target=stock"
        data = _get_json(url)
        items = [
            {"code": it.get("code"), "name": it.get("name"), "market": it.get("typeName") or ""}
            for it in (data.get("items") or [])
            if it.get("nationCode") == "KOR" and it.get("code")
        ][:12]
        return jsonify({"items": items})
    except Exception as e:
        return jsonify({"items": [], "error": str(e)})


def _agg_candles(daily: list[dict], period: str) -> list[dict]:
    if period == "day" or not daily:
        return daily[-220:]
    buckets = {}
    for c in daily:
        d = c["date"]
        if period == "month":
            key = d[:6]
        else:
            dt = datetime.strptime(d, "%Y%m%d")
            iso = dt.isocalendar()
            key = f"{iso[0]}W{iso[1]:02d}"
        if key not in buckets:
            buckets[key] = dict(c)
        else:
            b = buckets[key]
            b["high"] = max(b["high"], c["high"])
            b["low"] = min(b["low"], c["low"])
            b["close"] = c["close"]
            b["date"] = c["date"]
            b["volume"] += c.get("volume", 0)
    return list(buckets.values())[-220:]


def _fetch_macro_chart(mkey: str, period: str) -> list[dict]:
    now_dt = datetime.now()
    days_back = {"day": 1825, "week": 3650, "month": 7300}[period]
    start_str = (now_dt - timedelta(days=days_back)).strftime("%Y%m%d0000")
    end_str = (now_dt + timedelta(days=2)).strftime("%Y%m%d2359")

    if mkey in ("kospi", "kosdaq"):
        idx_code = mkey.upper()
        url = f"https://api.stock.naver.com/chart/domestic/index/{idx_code}/{period}?startDateTime={start_str}&endDateTime={end_str}"
        raw = _get_json(url)
        return [
            {
                "date": str(c.get("localDate") or ""),
                "open": float(c.get("openPrice") or c.get("closePrice") or 0),
                "high": float(c.get("highPrice") or c.get("closePrice") or 0),
                "low": float(c.get("lowPrice") or c.get("closePrice") or 0),
                "close": float(c.get("closePrice") or 0),
                "volume": int(c.get("accumulatedTradingVolume") or 0),
            }
            for c in (raw or []) if c.get("closePrice") is not None
        ][-1200:]

    world_map = {"sp500": ".INX", "nasdaq": ".IXIC", "sox": ".SOX"}
    if mkey in world_map:
        wcode = world_map[mkey]
        rows = []
        pages = 12 if period == "day" else 18
        for p in range(1, pages + 1):
            try:
                part = _get_json(f"https://api.stock.naver.com/index/{wcode}/price?page={p}&pageSize=60")
                if not part:
                    break
                rows.extend(part)
            except Exception:
                break
        daily = []
        for r in reversed(rows):
            dt_s = str(r.get("localTradedAt") or "")[:10].replace("-", "")
            cl = _to_float(r.get("closePrice"))
            if not dt_s or cl is None:
                continue
            op = _to_float(r.get("openPrice")) or cl
            hi = _to_float(r.get("highPrice")) or max(op, cl)
            lo = _to_float(r.get("lowPrice")) or min(op, cl)
            daily.append({"date": dt_s, "open": op, "high": hi, "low": lo, "close": cl, "volume": 0})
        return _agg_candles(daily, period)

    if mkey == "btc":
        ep = {"day": "days", "week": "weeks", "month": "months"}[period]
        raw = _get_json(f"https://api.upbit.com/v1/candles/{ep}?market=KRW-BTC&count=200")
        out = []
        for c in reversed(raw):
            dt_s = str(c.get("candle_date_time_kst") or "")[:10].replace("-", "")
            out.append({
                "date": dt_s,
                "open": float(c.get("opening_price") or 0),
                "high": float(c.get("high_price") or 0),
                "low": float(c.get("low_price") or 0),
                "close": float(c.get("trade_price") or 0),
                "volume": int(float(c.get("candle_acc_trade_volume") or 0)),
            })
        return out

    mkt_map = {
        "us10y": ("bond", "US10YT=RR"),
        "usdkrw": ("exchange", "FX_USDKRW"),
        "wti": ("energy", "CLcv1"),
        "gold": ("metals", "GCcv1"),
    }
    if mkey in mkt_map:
        cat, rcode = mkt_map[mkey]
        rows = []
        pages = 4 if period == "day" else 8
        for p in range(1, pages + 1):
            try:
                d = _get_json(f"https://m.stock.naver.com/front-api/marketIndex/prices?category={cat}&reutersCode={rcode}&page={p}&pageSize=60")
                part = d.get("result") or []
                if not part:
                    break
                rows.extend(part)
            except Exception:
                break
        daily = []
        for r in reversed(rows):
            dt_s = str(r.get("localTradedAt") or "")[:10].replace("-", "")
            cl = _to_float(r.get("closePrice"))
            if not dt_s or cl is None:
                continue
            op = _to_float(r.get("openPrice")) or cl
            hi = _to_float(r.get("highPrice")) or max(op, cl)
            lo = _to_float(r.get("lowPrice")) or min(op, cl)
            daily.append({"date": dt_s, "open": op, "high": hi, "low": lo, "close": cl, "volume": 0})
        return _agg_candles(daily, period)
    return []


@app.get("/api/financials")
def api_financials():
    code = (request.args.get("code") or "").strip().upper()
    freq = (request.args.get("freq") or "Y").strip().upper()  # Y or Q
    scope = (request.args.get("scope") or "4").strip()  # 4=연결, 3=별도
    if freq not in ("Y", "Q"):
        freq = "Y"
    if scope not in ("4", "3"):
        scope = "4"
    if not code:
        return jsonify({"years": [], "rows": []})

    def _to_10b(raw_s: str) -> str:
        v = _to_float(raw_s)
        if v is None:
            return "-"
        b = v / 10.0
        if abs(b) >= 100:
            return f"{int(round(b)):,}"
        return f"{b:,.1f}"

    try:
        hdrs = {"User-Agent": "Mozilla/5.0"}
        main_url = f"https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx?cmp_cd={code}"
        main_html = _get_text(main_url)
        em = re.search(r"encparam\s*:\s*['\"]([^'\"]+)['\"]", main_html)
        if not em:
            raise ValueError("no encparam")
        enc = em.group(1)

        def _fetch_wr(ft: str) -> str:
            u = f"https://navercomp.wisereport.co.kr/v2/company/ajax/cF1001.aspx?cmp_cd={code}&fin_typ={ft}&freq_typ={freq}&encparam={enc}&id=0"
            req = urllib.request.Request(u, headers={**hdrs, "Referer": main_url})
            return urllib.request.urlopen(req, timeout=8).read().decode("utf-8", "ignore")

        tbl_html = _fetch_wr(scope)
        ths = [re.sub(r"<[^>]+>|\s+", " ", x).strip() for x in re.findall(r"<th[^>]*>(.*?)</th>", tbl_html, re.S)]
        cols_all = [x for x in ths if re.search(r"20\d\d/\d\d", x)]
        if not cols_all and scope == "4":
            tbl_html = _fetch_wr("0")
            ths = [re.sub(r"<[^>]+>|\s+", " ", x).strip() for x in re.findall(r"<th[^>]*>(.*?)</th>", tbl_html, re.S)]
            cols_all = [x for x in ths if re.search(r"20\d\d/\d\d", x)]

        parsed_cols = []
        for idx, c in enumerate(cols_all):
            m = re.search(r"(20\d\d/\d\d(?:\(E\))?)", c)
            if m:
                lbl = m.group(1).replace("/", ".")
                parsed_cols.append({"idx": idx, "label": lbl, "isEst": "(E)" in lbl})

        actuals = [c for c in parsed_cols if not c["isEst"]]
        ests = [c for c in parsed_cols if c["isEst"]]
        if freq == "Y":
            picked = (actuals[-4:] + ests[:1]) if actuals else parsed_cols[:5]
            if len(picked) < 5:
                picked = parsed_cols[:5]
        else:
            picked = actuals[-4:] if len(actuals) >= 4 else parsed_cols[:4]

        want_order = [("매출액", "매출액", True), ("영업이익", "영업이익", True), ("당기순이익", "당기순이익", True), ("영업이익률", "영업이익률", False), ("ROE(%)", "ROE", False)]
        row_map = {}
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl_html, re.S):
            cells = [re.sub(r"<[^>]+>|\s+", " ", c).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
            if not cells:
                continue
            row_map[cells[0]] = cells[1:]

        rows = []
        for raw_key, disp_name, is_amt in want_order:
            vals_all = row_map.get(raw_key)
            if not vals_all:
                continue
            vals = []
            for c in picked:
                i = c["idx"]
                raw_v = vals_all[i] if i < len(vals_all) else ""
                if is_amt:
                    vals.append(_to_10b(raw_v))
                else:
                    fv = _to_float(raw_v)
                    vals.append(f"{fv:.2f}" if fv is not None else "-")
            rows.append({"title": disp_name, "values": vals})

        return jsonify({"years": [{"label": c["label"], "isEst": c["isEst"]} for c in picked], "rows": rows})
    except Exception:
        return jsonify({"years": [], "rows": []})


@app.get("/api/chart")
def api_chart():
    code = (request.args.get("code") or "").strip().upper()
    period = (request.args.get("period") or "day").strip().lower()
    if period not in ("day", "week", "month"):
        period = "day"
    if not code:
        return jsonify({"candles": []})

    if code.startswith("MACRO:"):
        mkey = code.split(":", 1)[1].lower()
        try:
            candles = _fetch_macro_chart(mkey, period)
            return jsonify({"code": code, "period": period, "candles": candles})
        except Exception as e:
            return jsonify({"code": code, "period": period, "candles": [], "error": str(e)})

    now_dt = datetime.now()
    days_back = {"day": 1825, "week": 3650, "month": 7300}[period]
    start_str = (now_dt - timedelta(days=days_back)).strftime("%Y%m%d0000")
    end_str = (now_dt + timedelta(days=2)).strftime("%Y%m%d2359")
    try:
        url = f"https://api.stock.naver.com/chart/domestic/item/{code}/{period}?startDateTime={start_str}&endDateTime={end_str}"
        raw = _get_json(url)
        candles = [
            {
                "date": c.get("localDate") or "",
                "open": c.get("openPrice"),
                "high": c.get("highPrice"),
                "low": c.get("lowPrice"),
                "close": c.get("closePrice"),
                "vol": c.get("accumulatedTradingVolume") or 0,
            }
            for c in (raw or [])
            if c.get("closePrice") is not None
        ]
        return jsonify({"code": code, "period": period, "candles": candles[-1200:]})
    except Exception as e:
        return jsonify({"code": code, "period": period, "candles": [], "error": str(e)})


_BIO_DEALS_CACHE = {"ts": 0, "items": []}


@app.get("/api/bio-deals")
def api_bio_deals():
    import email.utils
    import xml.etree.ElementTree as ET

    force = request.args.get("refresh") == "1"
    now = time.time()
    if not force and _BIO_DEALS_CACHE["items"] and now - _BIO_DEALS_CACHE["ts"] < 600:
        return jsonify({"items": _BIO_DEALS_CACHE["items"], "cached": True})

    out = []
    queries = [
        ("국내", "바이오 기술이전 OR M&A OR 인수 OR 라이선스", "ko&gl=KR&ceid=KR:ko"),
        ("글로벌", "biotech licensing deal OR buyout OR acquisition billion OR million", "en-US&gl=US&ceid=US:en"),
    ]
    for region, q, hl in queries:
        try:
            url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl={hl}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            xml_data = urllib.request.urlopen(req, timeout=6).read()
            root = ET.fromstring(xml_data)
            for it in root.findall(".//item")[:8]:
                raw_title = (it.findtext("title") or "").strip()
                src = ""
                if " - " in raw_title:
                    parts = raw_title.rsplit(" - ", 1)
                    raw_title, src = parts[0].strip(), parts[1].strip()
                pub_raw = (it.findtext("pubDate") or "").strip()
                date_str = pub_raw[:16]
                try:
                    dt = email.utils.parsedate_to_datetime(pub_raw)
                    date_str = dt.astimezone(timezone(timedelta(hours=9))).strftime("%m-%d %H:%M")
                except Exception:
                    pass
                out.append({
                    "region": region,
                    "title": raw_title,
                    "source": src or region,
                    "date": date_str,
                    "link": (it.findtext("link") or "").strip(),
                })
        except Exception:
            pass
    if out:
        _BIO_DEALS_CACHE["ts"] = now
        _BIO_DEALS_CACHE["items"] = out
    return jsonify({"items": _BIO_DEALS_CACHE["items"], "cached": False})


_BIO_LIVE_CACHE = {
    "clinical": {"ts": 0, "items": []},
    "conference": {"ts": 0, "items": []},
}

_BIO_RSS_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"


def _bio_rss_items(query, hl, limit=8):
    """Google News RSS 한 쿼리 → 제목·언론사·KST 시각·링크 (+정렬용 _ts)"""
    import email.utils
    import xml.etree.ElementTree as ET

    items = []
    try:
        url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl={hl}"
        req = urllib.request.Request(url, headers={"User-Agent": _BIO_RSS_UA})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=6).read())
    except Exception:
        return items
    for it in root.findall(".//item")[:limit]:
        title = (it.findtext("title") or "").strip()
        if not title:
            continue
        source = ""
        if " - " in title:
            title, source = [p.strip() for p in title.rsplit(" - ", 1)]
        pub_raw = (it.findtext("pubDate") or "").strip()
        stamp, date_str = 0.0, pub_raw[:16]
        try:
            dt = email.utils.parsedate_to_datetime(pub_raw).astimezone(timezone(timedelta(hours=9)))
            stamp, date_str = dt.timestamp(), dt.strftime("%m-%d %H:%M")
        except Exception:
            pass
        if not title:
            continue
        items.append({
            "title": title,
            "source": source,
            "date": date_str,
            "link": (it.findtext("link") or "").strip(),
            "_ts": stamp,
        })
    return items


def _bio_phase_tag(title):
    t = title or ""
    for label, pat in (
        ("3상", r"3상|phase\s*(3|iii)"),
        ("2상", r"2상|phase\s*(2|ii)"),
        ("1상", r"1상|phase\s*1(?!\d)|first-in-human"),
    ):
        if re.search(pat, t, re.I):
            return label
    if re.search(r"식약처|품목허가|국내\s*허가", t):
        return "식약처"
    if re.search(r"\bfda\b", t, re.I):
        return "FDA"
    if re.search(r"임상|trial", t, re.I):
        return "임상"
    if re.search(r"허가|승인|approval", t, re.I):
        return "허가"
    return ""


_BIO_NOISE_KW = ("화장품", "뷰티", "미용", "건강기능식품", "인디 브랜드", "화장품업계")
_BIO_CONF_TAGS = (
    ("ASH", r"(?<![A-Za-z])ASH(?![A-Za-z])|미국혈액학회"),
    ("SABCS", r"(?<![A-Za-z])SABCS(?![A-Za-z])|샌안토니오\s*유방암"),
    ("JPM", r"(?<![A-Za-z])JPM(?![A-Za-z])|JP\s?모건|J\.?\s?P\.?\s?Morgan"),
    ("ASCO", r"(?<![A-Za-z])ASCO(?![A-Za-z])|미국임상종양학회"),
    ("AACR", r"(?<![A-Za-z])AACR(?![A-Za-z])"),
    ("ESMO", r"(?<![A-Za-z])ESMO(?![A-Za-z])"),
    ("BIO USA", r"(?<![A-Za-z])BIO\s?(USA|International)(?![A-Za-z])"),
    ("ADA", r"(?<![A-Za-z])ADA(?![A-Za-z])|미국당뇨병학회"),
    ("AHA", r"(?<![A-Za-z])AHA(?![A-Za-z])|미국심장학회"),
)


def _bio_conf_tag(title):
    t = title or ""
    for label, pat in _BIO_CONF_TAGS:
        if re.search(pat, t, re.I):
            return label
    if re.search(r"학회|학술대회|심포지엄|congress|annual meeting", t, re.I):
        return "학회"
    return ""


def _bio_live_feed(key, queries, tagger, max_items=14, max_age_days=21):
    force = request.args.get("refresh") == "1"
    now = time.time()
    cache = _BIO_LIVE_CACHE[key]
    if not force and cache["items"] and now - cache["ts"] < 600:
        return jsonify({"items": cache["items"], "cached": True})

    fetched = []
    try:
        with ThreadPoolExecutor(max_workers=max(1, len(queries))) as pool:
            futures = {pool.submit(_bio_rss_items, q, hl, 8): region for region, q, hl in queries}
            for fut in as_completed(futures):
                region = futures[fut]
                try:
                    for it in fut.result():
                        it["region"] = region
                        fetched.append(it)
                except Exception:
                    pass
    except Exception:
        pass

    cutoff = now - max_age_days * 86400
    fetched.sort(key=lambda x: x.get("_ts") or 0, reverse=True)
    out, seen = [], []
    for it in fetched:
        if it.get("_ts") and it["_ts"] < cutoff:
            continue
        if any(nk in it["title"] for nk in _BIO_NOISE_KW):
            continue
        norm = re.sub(r"[^0-9A-Za-z가-힣]", "", it["title"]).lower()
        if not norm:
            continue
        dup = False
        for s in seen:
            if norm == s or (len(norm) >= 12 and (norm in s or s in norm)):
                dup = True
                break
            if difflib.SequenceMatcher(None, norm, s).ratio() >= 0.65:
                dup = True
                break
        if dup:
            continue
        seen.append(norm)
        out.append({
            "region": it["region"],
            "tag": tagger(it["title"]),
            "title": it["title"],
            "source": it.get("source") or it["region"],
            "date": it["date"],
            "link": it["link"],
        })
        if len(out) >= max_items:
            break

    if not out and cache["items"]:
        return jsonify({"items": cache["items"], "cached": True, "stale": True})
    cache["ts"] = now
    cache["items"] = out
    return jsonify({"items": out, "cached": False})


_BIO_CLINICAL_QUERIES = [
    ("국내", "(임상 3상 OR 임상 2상 OR 임상 1상 OR 임상시험 결과) when:14d", "ko&gl=KR&ceid=KR:ko"),
    ("국내", "(FDA 승인 OR 식약처 허가 OR 품목허가 OR 신약 허가) when:14d", "ko&gl=KR&ceid=KR:ko"),
    ("글로벌", "(Phase 3 OR Phase 2) (clinical trial results OR topline data OR trial data) when:14d", "en-US&gl=US&ceid=US:en"),
    ("글로벌", "(FDA approval OR FDA approves OR complete response letter) biotech when:14d", "en-US&gl=US&ceid=US:en"),
]

_BIO_CONF_QUERIES = [
    ("국내", "(ASH OR SABCS OR JP모건 헬스케어 OR ASCO OR AACR OR ESMO) when:21d", "ko&gl=KR&ceid=KR:ko"),
    ("국내", "(바이오 학회 OR 학술대회 발표 OR 임상 초록 OR 구두발표) when:21d", "ko&gl=KR&ceid=KR:ko"),
    ("글로벌", "(ASH OR SABCS OR AACR OR ASCO OR ESMO OR \"JPM healthcare\") (abstract OR data OR presentation) when:21d", "en-US&gl=US&ceid=US:en"),
    ("글로벌", "(biotech conference OR medical meeting) (data OR abstract) when:21d", "en-US&gl=US&ceid=US:en"),
]


@app.get("/api/bio-clinical")
def api_bio_clinical():
    return _bio_live_feed("clinical", _BIO_CLINICAL_QUERIES, _bio_phase_tag, max_items=14, max_age_days=21)


@app.get("/api/bio-conferences")
def api_bio_conferences():
    return _bio_live_feed("conference", _BIO_CONF_QUERIES, _bio_conf_tag, max_items=14, max_age_days=30)


@app.get("/api/news")
def api_news():
    code = (request.args.get("code") or "").strip()
    if not code:
        return jsonify({"news": [], "disclosures": []})
    news_list = []
    disc_list = []

    stock_name = ""
    try:
        cached = _STOCK_CACHE.get(code.upper())
        if cached:
            stock_name = cached[1].get("name") or ""
        if not stock_name:
            b = _get_json(f"https://m.stock.naver.com/api/stock/{code}/basic")
            stock_name = b.get("stockName") or ""
    except Exception:
        pass

    core_name = re.sub(r"(홀딩스|지주|우B|우)$", "", stock_name).strip()
    fin_kw = ("실적", "매출", "영업이익", "배당", "자사주", "소각", "지분", "주가", "목표가", "투자", "수주", "계약", "임상", "허가", "공시", "상법", "밸류업", "승계", "상속", "분쟁", "인수", "합병")
    noise_kw = ("[포토]", "[인사]", "[부고]", "[화촉]", "[표]", "[트렌드+", "봉사단", "기부", "나눔", "팝업스토어")

    def _has_name(text: str, nm: str) -> bool:
        if not nm or len(nm) < 2:
            return False
        if re.fullmatch(r"[A-Za-z0-9]+", nm):
            return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(nm)}(?![A-Za-z0-9])", text, re.I))
        return nm in text

    try:
        raw_news = _get_json(f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=30&page=1")
        candidates = []
        seen_titles = set()
        for group in (raw_news or []):
            for art in (group.get("items") or []):
                title = html_lib.unescape(art.get("titleFull") or art.get("title") or "").strip()
                body = html_lib.unescape(art.get("body") or "").strip()
                if not title:
                    continue
                norm = re.sub(r"[^가-힣A-Za-z0-9]", "", title)[:16]
                if norm and norm in seen_titles:
                    continue

                if any(nk in title for nk in noise_kw):
                    continue

                score = 0
                if _has_name(title, stock_name) or _has_name(title, core_name):
                    score += 3
                if _has_name(body, stock_name) or _has_name(body, core_name):
                    score += 1
                if any(fk in title or fk in body for fk in fin_kw):
                    score += 1

                # 제목·본문 모두 종목명 없으면 제외 (단순 키워드/업종 뭉뚱그린 기사 필터링)
                if not (_has_name(title, stock_name) or _has_name(title, core_name) or _has_name(body, stock_name) or _has_name(body, core_name)):
                    continue

                seen_titles.add(norm)
                oid = art.get("officeId", "")
                aid = art.get("articleId", "")
                candidates.append((
                    score,
                    art.get("datetime") or "",
                    {
                        "title": title,
                        "office": art.get("officeName") or "",
                        "dt": art.get("datetime") or "",
                        "url": f"https://n.news.naver.com/mnews/article/{oid}/{aid}" if oid and aid else "",
                    },
                ))
        candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        news_list = [c[2] for c in candidates[:12]]
    except Exception:
        pass

    try:
        raw_disc = _get_json(f"https://m.stock.naver.com/api/stock/{code}/disclosure?pageSize=10&page=1")
        for d in (raw_disc or [])[:10]:
            did = d.get("disclosureId") or ""
            dt_raw = (d.get("datetime") or "").replace("T", " ")[:16]
            disc_list.append({
                "title": html_lib.unescape((d.get("title") or "").strip()),
                "source": d.get("author") or "공시",
                "dt": dt_raw,
                "url": f"https://m.stock.naver.com/domestic/stock/{code}/notice/{did}" if did else f"https://m.stock.naver.com/domestic/stock/{code}/notice",
            })
    except Exception:
        pass

    return jsonify({"news": news_list, "disclosures": disc_list})


@app.get("/api/auth/config")
def api_auth_config():
    return jsonify({
        "googleClientId": GOOGLE_CLIENT_ID,
        "dbEnabled": bool(DATABASE_URL),
    })


@app.get("/api/auth/me")
def api_auth_me():
    u = session.get("user")
    is_owner = bool(u and (u.get("email") or "").lower() == "lgb07128@gmail.com")
    return jsonify({"user": u, "isOwner": is_owner})


@app.post("/api/feedback")
def api_feedback_post():
    if not DATABASE_URL:
        return jsonify({"ok": False, "error": "db_not_configured"}), 503
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()
    if not msg or len(msg) > 1000:
        return jsonify({"ok": False, "error": "invalid_message"}), 400
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO user_feedback (message) VALUES (%s)", (msg,))
            conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/api/feedback")
def api_feedback_get():
    u = session.get("user")
    if not u or (u.get("email") or "").lower() != "lgb07128@gmail.com":
        return jsonify({"error": "forbidden"}), 403
    if not DATABASE_URL:
        return jsonify({"items": []})
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, message, to_char(created_at AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD HH24:MI') FROM user_feedback ORDER BY id DESC LIMIT 100")
                rows = cur.fetchall()
        return jsonify({"items": [{"id": r[0], "message": r[1], "createdAt": r[2]} for r in rows]})
    except Exception as e:
        return jsonify({"items": [], "error": str(e)}), 500


@app.delete("/api/feedback/<int:fid>")
def api_feedback_delete(fid):
    u = session.get("user")
    if not u or (u.get("email") or "").lower() != "lgb07128@gmail.com":
        return jsonify({"error": "forbidden"}), 403
    try:
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM user_feedback WHERE id = %s", (fid,))
            conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


def _board_author_key():
    u = session.get("user")
    if u and u.get("sub"):
        return f"u:{u['sub']}"
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "anon").split(",")[0].strip()
    return f"ip:{ip}"


def _is_board_owner():
    u = session.get("user")
    return bool(u and (u.get("email") or "").lower() == "lgb07128@gmail.com")


@app.get("/api/board/posts")
def api_board_posts_get():
    if not DATABASE_URL:
        return jsonify({"items": []})
    ak = _board_author_key()
    owner = _is_board_owner()
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT p.id, p.author_key, p.nickname, p.title, p.body,
                           to_char(p.created_at AT TIME ZONE 'Asia/Seoul', 'MM-DD HH24:MI'),
                           (SELECT COUNT(*) FROM board_comments c WHERE c.post_id = p.id)
                    FROM board_posts p
                    ORDER BY p.id DESC
                    LIMIT 50
                """)
                rows = cur.fetchall()
        return jsonify({
            "items": [{
                "id": r[0],
                "nickname": r[2],
                "title": r[3],
                "body": r[4],
                "createdAt": r[5],
                "commentCount": int(r[6] or 0),
                "canDelete": owner or (r[1] == ak),
            } for r in rows]
        })
    except Exception as e:
        return jsonify({"items": [], "error": str(e)}), 500


@app.post("/api/board/posts")
def api_board_posts_post():
    if not DATABASE_URL:
        return jsonify({"ok": False, "error": "db_not_configured"}), 503
    data = request.get_json(silent=True) or {}
    nick = (data.get("nickname") or "").strip()[:20] or "익명"
    title = (data.get("title") or "").strip()
    body = (data.get("body") or "").strip()
    if not title or len(title) > 100 or not body or len(body) > 2000:
        return jsonify({"ok": False, "error": "제목(1~100자)과 본문(1~2000자)을 입력해 주세요."}), 400
    ak = _board_author_key()
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM board_posts WHERE author_key = %s AND created_at > NOW() - INTERVAL '24 hours'",
                    (ak,),
                )
                cnt = cur.fetchone()[0]
                if cnt >= 5:
                    return jsonify({"ok": False, "error": "도배 방지를 위해 글은 하루 최대 5개까지만 작성할 수 있어요."}), 429
                cur.execute(
                    "INSERT INTO board_posts (author_key, nickname, title, body) VALUES (%s, %s, %s, %s) RETURNING id",
                    (ak, nick, title, body),
                )
                pid = cur.fetchone()[0]
            conn.commit()
        return jsonify({"ok": True, "id": pid})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.delete("/api/board/posts/<int:pid>")
def api_board_posts_delete(pid):
    if not DATABASE_URL:
        return jsonify({"ok": False}), 503
    ak = _board_author_key()
    owner = _is_board_owner()
    try:
        with _db_conn() as conn:
            with conn.cursor() as cur:
                if owner:
                    cur.execute("DELETE FROM board_posts WHERE id = %s", (pid,))
                else:
                    cur.execute("DELETE FROM board_posts WHERE id = %s AND author_key = %s", (pid, ak))
            conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/api/board/posts/<int:pid>/comments")
def api_board_comments_get(pid):
    if not DATABASE_URL:
        return jsonify({"items": []})
    ak = _board_author_key()
    owner = _is_board_owner()
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, author_key, nickname, body,
                           to_char(created_at AT TIME ZONE 'Asia/Seoul', 'MM-DD HH24:MI')
                    FROM board_comments
                    WHERE post_id = %s
                    ORDER BY id ASC
                    LIMIT 100
                """, (pid,))
                rows = cur.fetchall()
        return jsonify({
            "items": [{
                "id": r[0],
                "nickname": r[2],
                "body": r[3],
                "createdAt": r[4],
                "canDelete": owner or (r[1] == ak),
            } for r in rows]
        })
    except Exception as e:
        return jsonify({"items": [], "error": str(e)}), 500


@app.post("/api/board/posts/<int:pid>/comments")
def api_board_comments_post(pid):
    if not DATABASE_URL:
        return jsonify({"ok": False, "error": "db_not_configured"}), 503
    data = request.get_json(silent=True) or {}
    nick = (data.get("nickname") or "").strip()[:20] or "익명"
    body = (data.get("body") or "").strip()
    if not body or len(body) > 500:
        return jsonify({"ok": False, "error": "댓글 내용(1~500자)을 입력해 주세요."}), 400
    ak = _board_author_key()
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM board_comments WHERE author_key = %s AND created_at > NOW() - INTERVAL '1 minute'",
                    (ak,),
                )
                cnt = cur.fetchone()[0]
                if cnt >= 3:
                    return jsonify({"ok": False, "error": "도배 방지를 위해 댓글은 1분에 연속 3개까지만 작성할 수 있어요."}), 429
                cur.execute(
                    "INSERT INTO board_comments (post_id, author_key, nickname, body) VALUES (%s, %s, %s, %s) RETURNING id",
                    (pid, ak, nick, body),
                )
                cid = cur.fetchone()[0]
            conn.commit()
        return jsonify({"ok": True, "id": cid})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.delete("/api/board/comments/<int:cid>")
def api_board_comments_delete(cid):
    if not DATABASE_URL:
        return jsonify({"ok": False}), 503
    ak = _board_author_key()
    owner = _is_board_owner()
    try:
        with _db_conn() as conn:
            with conn.cursor() as cur:
                if owner:
                    cur.execute("DELETE FROM board_comments WHERE id = %s", (cid,))
                else:
                    cur.execute("DELETE FROM board_comments WHERE id = %s AND author_key = %s", (cid, ak))
            conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/api/auth/google")
def api_auth_google():
    data = request.get_json(silent=True) or {}
    token = (data.get("credential") or "").strip()
    if not token or not GOOGLE_CLIENT_ID:
        return jsonify({"error": "missing_token_or_client"}), 400
    try:
        url = f"https://oauth2.googleapis.com/tokeninfo?id_token={urllib.parse.quote(token)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        if info.get("aud") != GOOGLE_CLIENT_ID:
            return jsonify({"error": "invalid_audience"}), 401
        user = {
            "id": info.get("sub"),
            "email": info.get("email") or "",
            "name": info.get("name") or info.get("email") or "User",
            "picture": info.get("picture") or "",
        }
        session["user"] = user
        return jsonify({"user": user})
    except Exception as e:
        return jsonify({"error": str(e)}), 401


@app.post("/api/auth/logout")
def api_auth_logout():
    session.pop("user", None)
    return jsonify({"ok": True})


@app.get("/api/user/watchlist")
def api_user_watchlist_get():
    user = session.get("user")
    if not user or not DATABASE_URL:
        return jsonify({"items": []})
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT payload FROM user_watchlists WHERE user_id = %s ORDER BY updated_at ASC", (user["id"],))
                rows = cur.fetchall()
        items = [r[0] if isinstance(r[0], dict) else json.loads(r[0]) for r in rows]
        return jsonify({"items": items})
    except Exception as e:
        return jsonify({"items": [], "error": str(e)})


@app.post("/api/user/watchlist")
def api_user_watchlist_post():
    user = session.get("user")
    if not user or not DATABASE_URL:
        return jsonify({"ok": False}), 401
    item = request.get_json(silent=True) or {}
    ticker = (item.get("ticker") or item.get("id") or "").strip().upper()
    if not ticker:
        return jsonify({"ok": False}), 400
    try:
        _init_db()
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO user_watchlists (user_id, ticker, payload, updated_at)
                    VALUES (%s, %s, %s::jsonb, NOW())
                    ON CONFLICT (user_id, ticker)
                    DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW()
                    """,
                    (user["id"], ticker, json.dumps(item, ensure_ascii=False)),
                )
            conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.delete("/api/user/watchlist/<ticker>")
def api_user_watchlist_delete(ticker):
    user = session.get("user")
    if not user or not DATABASE_URL:
        return jsonify({"ok": False}), 401
    try:
        with _db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM user_watchlists WHERE user_id = %s AND ticker = %s", (user["id"], ticker.strip().upper()))
            conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/privacy")
def privacy_page():
    return """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SRS Dashboard 개인정보처리방침</title></head><body style="font-family:sans-serif;max-width:680px;margin:40px auto;padding:0 16px;line-height:1.6;"><h1>SRS Dashboard 개인정보처리방침</h1><p>SRS Dashboard(https://srs-board.onrender.com)는 Google 로그인 시 사용자 식별자(sub), 이름, 이메일을 본인 전용 관심종목 저장 및 기기 간 동기화 목적으로만 사용합니다.</p><p>수집된 정보는 제3자에게 제공하거나 판매하지 않으며, 로그아웃 또는 요청 시 즉시 삭제할 수 있습니다.</p><p>문의: lgb07128@gmail.com</p></body></html>""", 200, {"Content-Type": "text/html; charset=utf-8"}


@app.get("/terms")
def terms_page():
    return """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SRS Dashboard 이용약관</title></head><body style="font-family:sans-serif;max-width:680px;margin:40px auto;padding:0 16px;line-height:1.6;"><h1>SRS Dashboard 이용약관</h1><p>SRS Dashboard는 국내외 증시 시세, 매크로 일정, 리포트 및 개인 관심종목 메모를 제공하는 정보 대시보드입니다.</p><p>본 서비스의 정보는 투자 참고용이며, 투자 판단의 최종 책임은 이용자 본인에게 있습니다.</p><p>문의: lgb07128@gmail.com</p></body></html>""", 200, {"Content-Type": "text/html; charset=utf-8"}


@app.get("/")
def serve_index():
    return send_from_directory(".", "index.html")


@app.get("/<path:filename>")
def serve_static_file(filename):
    return send_from_directory(".", filename)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
