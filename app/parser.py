"""'일일 포털 전송' 엑셀 파서. 시트 1개 = 하루. E~I열의 'ㅇ' 표시를 읽는다."""
import io
import re
from datetime import date

from openpyxl import load_workbook

KINDS = ["deep", "selfa", "selfb", "ext", "req"]
HEAD_KEY = {"심층": "deep", "자체A": "selfa", "자체B": "selfb", "외부원고": "ext"}
NO_MARK = {"", "0", "-", "x", "X", "×"}


def _norm(v) -> str:
    return re.sub(r"\s+", "", str(v)) if v is not None else ""


def norm_category(s: str) -> str:
    parts = [p.strip() for p in str(s or "").split(">") if p.strip()]
    return " > ".join(parts)


def guess_year(filename: str) -> int:
    m = re.search(r"(20\d{2})\s*(\d{1,2})\s*월", filename or "") or re.search(r"(20\d{2})", filename or "")
    return int(m.group(1)) if m else date.today().year


def _find_date(ws, year: int):
    for text in (ws["A1"].value, ws.title):
        m = re.search(r"(\d{1,2})\s*\.\s*(\d{1,2})", str(text or ""))
        if m:
            try:
                return date(year, int(m.group(1)), int(m.group(2))).isoformat()
            except ValueError:
                continue
    return None


def parse_workbook(data: bytes, year: int, filename: str = "") -> list[dict]:
    wb = load_workbook(io.BytesIO(data), data_only=True)
    out = []
    for ws in wb.worksheets:
        res = {"sheet": ws.title, "date": None, "rows": [], "warnings": []}
        out.append(res)
        # 헤더 행 찾기
        hdr_row, cols = None, {}
        for r in range(1, 11):
            names = {c: _norm(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)}
            if "기자명" in names.values():
                hdr_row = r
                for c, n in names.items():
                    if n == "카테고리":
                        cols["category"] = c
                    elif n == "제목":
                        cols["title"] = c
                    elif n == "기자명":
                        cols["reporter"] = c
                    elif n == "번호":
                        cols["seq"] = c
                    elif n in HEAD_KEY:
                        cols[HEAD_KEY[n]] = c
                    elif n.startswith("요청"):
                        cols["req"] = c
                break
        if not hdr_row or not {"title", "reporter"} <= cols.keys():
            res["warnings"].append("헤더(기자명/제목)를 찾지 못해 건너뜀")
            continue
        res["date"] = _find_date(ws, year)
        if not res["date"]:
            res["warnings"].append("날짜를 시트명/제목에서 찾지 못함")
            continue
        for r in range(hdr_row + 1, ws.max_row + 1):
            title = ws.cell(r, cols["title"]).value
            rep = ws.cell(r, cols["reporter"]).value
            if not title or not rep:
                continue
            marks = {}
            for k in KINDS:
                v = ws.cell(r, cols[k]).value if k in cols else None
                marks[k] = 0 if _norm(v) in NO_MARK else 1
            seq = ws.cell(r, cols["seq"]).value if "seq" in cols else None
            res["rows"].append({
                "seq": seq if isinstance(seq, int) else None,
                "category": norm_category(ws.cell(r, cols["category"]).value) if "category" in cols else "",
                "title": str(title).strip(),
                "reporter": str(rep).strip(),
                **marks,
            })
        n_unmarked = sum(1 for x in res["rows"] if not any(x[k] for k in KINDS))
        if n_unmarked:
            res["warnings"].append(f"'ㅇ' 표시가 없는 기사 {n_unmarked}건 (통계 합계에서 제외, 목록에서 수정 가능)")
        multi = sum(1 for x in res["rows"] if sum(x[k] for k in KINDS) > 1)
        if multi:
            res["warnings"].append(f"표시가 2개 이상인 기사 {multi}건 (항목별로 각각 집계)")
    return out
