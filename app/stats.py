"""기간 조회 통계: 기자별 / 부서별 / 카테고리별 (한글 보고서와 같은 구조)."""
import calendar
from datetime import date

from .db import DEPT_SQL, conn

KINDS = ["deep", "selfa", "selfb", "ext", "req"]


def _blank():
    return {k: 0 for k in KINDS} | {"total": 0}


def _add(t, r):
    for k in KINDS:
        t[k] += r[k]
    t["total"] = sum(t[k] for k in KINDS)


def period_label(frm: str, to: str) -> str:
    f, t = date.fromisoformat(frm), date.fromisoformat(to)
    if (f.year, f.month) == (t.year, t.month) and f.day == 1 and t.day == calendar.monthrange(t.year, t.month)[1]:
        return f"{f.month}월"
    return f"{frm} ~ {to}"


def build_report(frm: str, to: str, dept: str = "", reporter: str = "", category: str = "") -> dict:
    where, args = ["a.pub_date BETWEEN ? AND ?"], [frm, to]
    if reporter:
        where.append("a.reporter = ?"); args.append(reporter)
    if category:
        where.append("(a.category = ? OR a.category LIKE ?)"); args += [category, category + " > %"]
    sql = (f"SELECT a.reporter, a.category, a.deep, a.selfa, a.selfb, a.ext, a.req, {DEPT_SQL} AS dept "
           f"FROM articles a WHERE {' AND '.join(where)}")
    with conn() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
        reg = [dict(r) for r in c.execute(
            f"SELECT reporter, (SELECT dept FROM reporter_dept d WHERE d.reporter=r.reporter "
            f"AND d.start_date<=? ORDER BY d.start_date DESC LIMIT 1) AS dept "
            f"FROM (SELECT DISTINCT reporter FROM reporter_dept) r", [to])]
    unmarked = sum(1 for r in rows if not any(r[k] for k in KINDS))
    if dept:
        rows = [r for r in rows if r["dept"] == dept]
    rows = [r for r in rows if any(r[k] for k in KINDS)]

    # ① 기자별 (부서 그룹)
    by_rep: dict[tuple, dict] = {}
    for r in rows:
        t = by_rep.setdefault((r["dept"], r["reporter"]), _blank())
        _add(t, r)
    if not reporter and not category:  # 실적 없는 등록 기자도 0건으로 표기
        for g in reg:
            if g["dept"] and (not dept or g["dept"] == dept):
                by_rep.setdefault((g["dept"], g["reporter"]), _blank())
    groups: dict[str, list] = {}
    for (d, name), t in by_rep.items():
        groups.setdefault(d, []).append({"name": name, **t})
    reporters = []
    for d, lst in groups.items():
        lst.sort(key=lambda x: (-x["total"], x["name"]))
        s = _blank()
        for x in lst:
            _add(s, x)
        reporters.append({"dept": d, "rows": lst, "sum": s})
    reporters.sort(key=lambda g: (g["dept"] == "미지정", -g["sum"]["total"], g["dept"]))

    # ② 부서별
    depts, tot = [], _blank()
    for g in reporters:
        depts.append({"dept": g["dept"], "headcount": len(g["rows"]), **g["sum"]})
        _add(tot, g["sum"])
    dept_total = {"headcount": sum(d["headcount"] for d in depts), **tot}

    # ③ 카테고리별
    cats: dict[str, dict] = {}
    for r in rows:
        _add(cats.setdefault(r["category"] or "(카테고리 없음)", _blank()), r)
    categories = sorted(({"category": k, **v} for k, v in cats.items()), key=lambda x: x["category"], reverse=True)  # 카테고리 항목 내림차순
    cat_total = _blank()
    for x in categories:
        _add(cat_total, x)

    warnings = []
    if unmarked:
        warnings.append(f"'ㅇ' 표시가 없는 기사 {unmarked}건은 통계에서 제외되었습니다.")
    unassigned = [g for g in reporters if g["dept"] == "미지정"]
    if unassigned:
        names = ", ".join(x["name"] for x in unassigned[0]["rows"])
        warnings.append(f"부서가 지정되지 않은 기자: {names}")
    return {"from": frm, "to": to, "label": period_label(frm, to), "reporters": reporters,
            "grand": tot, "depts": depts, "dept_total": dept_total,
            "categories": categories, "cat_total": cat_total, "warnings": warnings}
