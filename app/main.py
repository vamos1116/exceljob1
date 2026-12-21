import re
import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import auth, exporters
from .db import DEPT_SQL, conn
from .parser import KINDS, guess_year, parse_workbook
from .stats import build_report

app = FastAPI(title="기사 생산현황", docs_url=None, redoc_url=None, openapi_url=None)
STATIC = Path(__file__).resolve().parent.parent / "static"
MAX_UPLOAD = 20 * 1024 * 1024


def _d(v: str) -> str:
    try:
        return date.fromisoformat(v).isoformat()
    except Exception:
        raise HTTPException(400, f"날짜 형식 오류: {v}")


async def _read_xlsx(f: UploadFile) -> bytes:
    if not (f.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(400, ".xlsx 파일만 업로드할 수 있습니다.")
    data = await f.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "파일이 너무 큽니다(20MB 제한).")
    if data[:2] != b"PK":
        raise HTTPException(400, "올바른 엑셀 파일이 아닙니다.")
    return data


OPEN_API = {"/api/me"}
CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"


@app.middleware("http")
async def guard(request: Request, call_next):
    p = request.url.path
    if p.startswith("/api/"):
        if request.method not in ("GET", "HEAD"):  # 다른 사이트에서 온 변경 요청 차단(CSRF)
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "허용되지 않은 요청 출처"}, 403)
        if p not in OPEN_API:
            user = auth.read_session(request.cookies.get(auth.COOKIE))
            if not user:
                return JSONResponse({"detail": "로그인이 필요합니다."}, 401)
            request.state.user = user
    resp = await call_next(request)
    resp.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                         "Referrer-Policy": "same-origin", "Content-Security-Policy": CSP})
    if p.startswith("/api/") or p.startswith("/auth/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def _https(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


@app.get("/api/me")
def me(request: Request):
    return {"user": auth.read_session(request.cookies.get(auth.COOKIE)), "configured": auth.configured()}


@app.get("/auth/login")
def auth_login(request: Request):
    if not auth.configured():
        return RedirectResponse("/?login_error=" + quote("서버에 NAVER WORKS 설정(.env)이 없습니다."), 302)
    url, tx = auth.begin()
    resp = RedirectResponse(url, 302)
    resp.set_cookie(auth.TX_COOKIE, tx, max_age=auth.TX_TTL, httponly=True, samesite="lax", secure=_https(request), path="/auth")
    return resp


@app.get("/auth/callback")
def auth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return RedirectResponse("/?login_error=" + quote("NAVER WORKS 로그인이 취소되었거나 실패했습니다."), 302)
    try:
        user = auth.finish(code, state, request.cookies.get(auth.TX_COOKIE))
    except auth.LoginError as e:
        resp = RedirectResponse("/?login_error=" + quote(str(e)), 302)
        resp.delete_cookie(auth.TX_COOKIE, path="/auth")
        return resp
    resp = RedirectResponse("/", 302)
    resp.delete_cookie(auth.TX_COOKIE, path="/auth")
    resp.set_cookie(auth.COOKIE, auth.make_session(user), max_age=auth.SESSION_TTL, httponly=True,
                    samesite="lax", secure=_https(request), path="/")
    return resp


@app.post("/auth/logout")
def auth_logout(request: Request):
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "허용되지 않은 요청 출처")
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path="/")
    return resp


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


# ---------- 업로드 ----------
@app.post("/api/upload/preview")
async def upload_preview(file: UploadFile = File(...), year: int = Form(0)):
    data = await _read_xlsx(file)
    year = year or guess_year(file.filename)
    try:
        sheets = parse_workbook(data, year, file.filename)
    except Exception:
        raise HTTPException(400, "엑셀을 읽을 수 없습니다. 형식을 확인해 주세요.")
    with conn() as c:
        known = {r[0] for r in c.execute("SELECT DISTINCT reporter FROM reporter_dept")}
        for s in sheets:
            s["exists"] = bool(s["date"] and c.execute("SELECT 1 FROM articles WHERE pub_date=? LIMIT 1", [s["date"]]).fetchone())
            s["unknown_reporters"] = sorted({r["reporter"] for r in s["rows"]} - known)
            s["count"] = len(s["rows"])
    return {"year": year, "sheets": sheets}


@app.post("/api/upload/commit")
async def upload_commit(file: UploadFile = File(...), year: int = Form(...), sheets: str = Form(""),
                        mode: str = Form("skip")):
    if mode not in ("skip", "overwrite"):
        raise HTTPException(400, "mode 오류")
    data = await _read_xlsx(file)
    chosen = {s for s in sheets.split("|") if s}
    saved, skipped = 0, []
    with conn() as c:
        for s in parse_workbook(data, year, file.filename):
            if s["sheet"] not in chosen or not s["date"]:
                continue
            exists = c.execute("SELECT 1 FROM articles WHERE pub_date=? LIMIT 1", [s["date"]]).fetchone()
            if exists and mode == "skip":
                skipped.append(s["date"])
                continue
            if exists:
                c.execute("DELETE FROM articles WHERE pub_date=?", [s["date"]])
            c.executemany(
                "INSERT INTO articles(pub_date,seq,category,title,reporter,deep,selfa,selfb,ext,req,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [(s["date"], r["seq"], r["category"], r["title"], r["reporter"], r["deep"], r["selfa"], r["selfb"],
                  r["ext"], r["req"], re.sub(r"[^\w.\- 가-힣]", "_", file.filename or "")[:100]) for r in s["rows"]])
            saved += len(s["rows"])
    return {"saved": saved, "skipped_dates": skipped}


# ---------- 통계 ----------
@app.get("/api/report")
def report(frm: str = Query(..., alias="from"), to: str = Query(...), dept: str = "", reporter: str = "", category: str = ""):
    return build_report(_d(frm), _d(to), dept, reporter, category)


FMT = {
    "xlsx": (exporters.to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "docx": (exporters.to_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "pdf": (exporters.to_pdf, "application/pdf"),
    "hwpx": (exporters.to_hwpx, "application/hwp+zip"),
}


@app.get("/api/report/download")
def download(fmt: str, frm: str = Query(..., alias="from"), to: str = Query(...), dept: str = "", reporter: str = "", category: str = ""):
    if fmt not in FMT:
        raise HTTPException(400, "지원하지 않는 형식")
    rep = build_report(_d(frm), _d(to), dept, reporter, category)
    fn, mime = FMT[fmt]
    name = quote(f"기자부서별 기사 생산현황_{frm}_{to}.{fmt}")
    return Response(fn(rep), media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})


@app.get("/api/calendar")
def calendar_view(frm: str = Query(..., alias="from"), to: str = Query(...)):
    """기간별 업로드 현황: {YYYY-MM-DD: 기사 수}"""
    with conn() as c:
        rows = c.execute("SELECT pub_date, COUNT(*) FROM articles WHERE pub_date BETWEEN ? AND ? GROUP BY pub_date",
                         [_d(frm), _d(to)])
        return {r[0]: r[1] for r in rows}


@app.get("/api/meta")
def meta():
    with conn() as c:
        depts = [r[0] for r in c.execute("SELECT DISTINCT dept FROM reporter_dept ORDER BY dept")]
        reps = [r[0] for r in c.execute("SELECT reporter FROM (SELECT reporter FROM reporter_dept UNION SELECT reporter FROM articles) ORDER BY 1")]
        cats = [r[0] for r in c.execute("SELECT DISTINCT category FROM articles WHERE category<>'' ORDER BY 1")]
        rng = c.execute("SELECT MIN(pub_date), MAX(pub_date) FROM articles").fetchone()
    return {"depts": depts, "reporters": reps, "categories": cats, "min": rng[0], "max": rng[1]}


# ---------- 기자-부서 ----------
class Rd(BaseModel):
    reporter: str = Field(min_length=1, max_length=40)
    dept: str = Field(min_length=1, max_length=40)
    start_date: str = "2000-01-01"


@app.get("/api/reporters")
def reporters_list(q: str = ""):
    with conn() as c:
        rows = c.execute("SELECT * FROM reporter_dept WHERE reporter LIKE ? OR dept LIKE ? ORDER BY dept, reporter, start_date",
                         [f"%{q}%", f"%{q}%"]).fetchall()
    return [dict(r) for r in rows]


def _dup():
    return HTTPException(409, "같은 기자·적용시작일이 이미 있습니다.")


@app.post("/api/reporters")
def reporters_add(b: Rd):
    try:
        with conn() as c:
            cur = c.execute("INSERT INTO reporter_dept(reporter,dept,start_date) VALUES(?,?,?)",
                            [b.reporter.strip(), b.dept.strip(), _d(b.start_date)])
        return {"id": cur.lastrowid}
    except sqlite3.IntegrityError:
        raise _dup()


@app.put("/api/reporters/{rid}")
def reporters_edit(rid: int, b: Rd):
    try:
        with conn() as c:
            cur = c.execute("UPDATE reporter_dept SET reporter=?, dept=?, start_date=? WHERE id=?",
                            [b.reporter.strip(), b.dept.strip(), _d(b.start_date), rid])
        if not cur.rowcount:
            raise HTTPException(404, "없는 항목")
    except sqlite3.IntegrityError:
        raise _dup()
    return {"ok": True}


@app.delete("/api/reporters/{rid}")
def reporters_del(rid: int):
    with conn() as c:
        c.execute("DELETE FROM reporter_dept WHERE id=?", [rid])
    return {"ok": True}


class Bulk(BaseModel):
    text: str = Field(max_length=200000)
    start_date: str = "2000-01-01"


@app.post("/api/reporters/bulk")
def reporters_bulk(b: Bulk):
    """한 줄에 '기자명,부서' (쉼표/탭). 같은 기자·시작일이면 부서를 갱신."""
    n = 0
    sd = _d(b.start_date)
    with conn() as c:
        for line in b.text.splitlines():
            p = [x.strip() for x in re.split(r"[,\t]", line) if x.strip()]
            if len(p) >= 2:
                c.execute("INSERT INTO reporter_dept(reporter,dept,start_date) VALUES(?,?,?) "
                          "ON CONFLICT(reporter,start_date) DO UPDATE SET dept=excluded.dept", [p[0][:40], p[1][:40], sd])
                n += 1
    return {"saved": n}


# ---------- 기사 목록 ----------
@app.get("/api/articles")
def articles(frm: str = Query("", alias="from"), to: str = "", reporter: str = "", category: str = "",
             q: str = "", page: int = 1, size: int = 50):
    where, args = ["1=1"], []
    if frm:
        where.append("a.pub_date>=?"); args.append(_d(frm))
    if to:
        where.append("a.pub_date<=?"); args.append(_d(to))
    if reporter:
        where.append("a.reporter=?"); args.append(reporter)
    if category:
        where.append("a.category LIKE ?"); args.append(category + "%")
    if q:
        where.append("a.title LIKE ?"); args.append(f"%{q}%")
    size = max(1, min(size, 200))
    with conn() as c:
        total = c.execute(f"SELECT COUNT(*) FROM articles a WHERE {' AND '.join(where)}", args).fetchone()[0]
        rows = c.execute(f"SELECT a.*, {DEPT_SQL} AS dept FROM articles a WHERE {' AND '.join(where)} "
                         f"ORDER BY a.pub_date DESC, a.seq LIMIT ? OFFSET ?", args + [size, (max(page, 1) - 1) * size]).fetchall()
    return {"total": total, "rows": [dict(r) for r in rows]}


class Art(BaseModel):
    category: str = Field(max_length=100)
    title: str = Field(min_length=1, max_length=500)
    reporter: str = Field(min_length=1, max_length=40)
    deep: int = Field(0, ge=0, le=1)
    selfa: int = Field(0, ge=0, le=1)
    selfb: int = Field(0, ge=0, le=1)
    ext: int = Field(0, ge=0, le=1)
    req: int = Field(0, ge=0, le=1)


@app.put("/api/articles/{aid}")
def article_edit(aid: int, b: Art):
    with conn() as c:
        cur = c.execute("UPDATE articles SET category=?,title=?,reporter=?,deep=?,selfa=?,selfb=?,ext=?,req=? WHERE id=?",
                        [b.category.strip(), b.title.strip(), b.reporter.strip(), b.deep, b.selfa, b.selfb, b.ext, b.req, aid])
    if not cur.rowcount:
        raise HTTPException(404, "없는 기사")
    return {"ok": True}


@app.delete("/api/articles/{aid}")
def article_del(aid: int):
    with conn() as c:
        c.execute("DELETE FROM articles WHERE id=?", [aid])
    return {"ok": True}
