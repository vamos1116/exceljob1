"""NAVER WORKS 로그인 (OAuth 2.0 Authorization Code Flow + OpenID Connect).

문서: https://developers.worksmobile.com/kr/docs/auth-oauth , /auth-oidc
설정은 환경변수(또는 프로젝트 루트의 .env, git 제외)로만 받는다. 비밀값은 코드/저장소에 두지 않는다.

  WORKS_CLIENT_ID, WORKS_CLIENT_SECRET   Developer Console의 OAuth 앱 정보
  WORKS_REDIRECT_URI                     콘솔에 등록한 Redirect URL (예: https://도메인/auth/callback)
  WORKS_TENANT_ID                        (선택) 있으면 ID Token 서명을 공개키로 검증
  WORKS_ALLOWED_DOMAINS / _EMAILS        접속을 허용할 계정의 이메일 도메인 / 이메일 목록(쉼표 구분). 둘 다 비면 모두 거부
  SECRET_KEY                             세션 서명 키(호스팅에서는 필수 권장, 없으면 data/secret.key 자동 생성)
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import jwt

from .db import BASE

AUTH_URL = "https://auth.worksmobile.com/oauth2/v2.0/authorize"
TOKEN_URL = "https://auth.worksmobile.com/oauth2/v2.0/token"
USERINFO_URL = "https://auth.worksmobile.com/oauth2/v2.0/userinfo"
ISSUER = "https://auth.worksmobile.com"
SESSION_TTL = 12 * 3600
TX_TTL = 600
COOKIE, TX_COOKIE = "session", "oauth_tx"


def _load_dotenv() -> None:
    p = BASE / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def cfg(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _csv(name: str) -> list[str]:
    return [x.strip().lower() for x in cfg(name).split(",") if x.strip()]


def _secret() -> bytes:
    if cfg("SECRET_KEY"):
        return cfg("SECRET_KEY").encode()
    p = Path(os.environ.get("APP_SECRET_FILE", BASE / "data" / "secret.key"))
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_hex(32))
    return p.read_text().strip().encode()


SECRET = _secret()


# ---- 서명된 쿠키 값 (세션, OAuth state/nonce) ----
def _sign(payload: dict, ttl: int) -> str:
    body = base64.urlsafe_b64encode(json.dumps({**payload, "exp": int(time.time()) + ttl}, ensure_ascii=False).encode()).decode()
    return f"{body}.{hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()}"


def _unsign(tok: str | None) -> dict | None:
    try:
        body, sig = (tok or "").rsplit(".", 1)
        if not hmac.compare_digest(sig, hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()):
            return None
        d = json.loads(base64.urlsafe_b64decode(body))
        return d if d.get("exp", 0) >= time.time() else None
    except Exception:
        return None


def make_session(user: dict) -> str:
    return _sign({"u": user}, SESSION_TTL)


def read_session(tok: str | None) -> dict | None:
    d = _unsign(tok)
    return d.get("u") if d else None


def configured() -> bool:
    return all(cfg(k) for k in ("WORKS_CLIENT_ID", "WORKS_CLIENT_SECRET", "WORKS_REDIRECT_URI"))


# ---- 로그인 시작 ----
def begin() -> tuple[str, str]:
    """(authorize URL, 서명된 tx 쿠키값)"""
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    q = urllib.parse.urlencode({
        "client_id": cfg("WORKS_CLIENT_ID"), "redirect_uri": cfg("WORKS_REDIRECT_URI"),
        "scope": "openid email profile", "response_type": "code", "state": state, "nonce": nonce})
    return f"{AUTH_URL}?{q}", _sign({"s": state, "n": nonce}, TX_TTL)


# ---- 외부 호출 (테스트에서 교체 가능) ----
def _post_token(code: str) -> dict:
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code", "code": code, "client_id": cfg("WORKS_CLIENT_ID"),
        "client_secret": cfg("WORKS_CLIENT_SECRET"), "redirect_uri": cfg("WORKS_REDIRECT_URI")}).encode()
    req = urllib.request.Request(TOKEN_URL, data, {"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def _userinfo(access_token: str) -> dict:
    req = urllib.request.Request(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def _signing_key(id_token: str):
    url = f"https://auth.worksmobile.com/oauth2/v2.0/certs/{cfg('WORKS_TENANT_ID')}"
    return jwt.PyJWKClient(url, timeout=15).get_signing_key_from_jwt(id_token).key


class LoginError(Exception):
    pass


def allowed(email: str) -> bool:
    e = (email or "").lower()
    dom = e.rsplit("@", 1)[-1] if "@" in e else ""
    return bool(e) and (e in _csv("WORKS_ALLOWED_EMAILS") or (dom != "" and dom in _csv("WORKS_ALLOWED_DOMAINS")))


# ---- 콜백 처리 ----
def finish(code: str, state: str, tx_cookie: str | None) -> dict:
    tx = _unsign(tx_cookie)
    if not tx or not state or not hmac.compare_digest(tx["s"], state):
        raise LoginError("로그인 요청이 유효하지 않거나 만료되었습니다. 다시 시도하세요.")
    try:
        tok = _post_token(code)
    except Exception:
        raise LoginError("NAVER WORKS 토큰 발급에 실패했습니다. (Client Secret/Redirect URL 확인)")
    idt = tok.get("id_token")
    if not idt or not tok.get("access_token"):
        raise LoginError("ID Token을 받지 못했습니다. 앱 Scope에 openid, email, profile이 있는지 확인하세요.")
    try:
        if cfg("WORKS_TENANT_ID"):  # 서명·iss·aud·exp 모두 검증
            claims = jwt.decode(idt, _signing_key(idt), algorithms=["RS256"], audience=cfg("WORKS_CLIENT_ID"),
                                issuer=ISSUER, leeway=60, options={"require": ["exp", "iat", "aud", "iss", "sub"]})
        else:  # 토큰 엔드포인트(TLS)에서 직접 받은 토큰: 클레임 검증 + UserInfo로 교차 확인
            if jwt.get_unverified_header(idt).get("alg") != "RS256":
                raise LoginError("ID Token 알고리즘이 올바르지 않습니다.")
            # verify_signature=False 이면 PyJWT가 다른 검증도 꺼버리므로 항목별로 명시적으로 켠다
            claims = jwt.decode(idt, options={"verify_signature": False, "verify_exp": True, "verify_iat": True,
                                              "verify_aud": True, "verify_iss": True,
                                              "require": ["exp", "iat", "aud", "iss", "sub"]},
                                audience=cfg("WORKS_CLIENT_ID"), issuer=ISSUER, leeway=60)
    except LoginError:
        raise
    except Exception as e:
        # 원인 진단용: 토큰 원문/비밀값은 제외하고 예외 종류와 공개 클레임(iss, aud, 시각)만 표시
        try:
            u = jwt.decode(idt, options={"verify_signature": False, "verify_exp": False, "verify_aud": False, "verify_iss": False, "verify_iat": False})
            hint = f" iss={u.get('iss')} aud={u.get('aud')} iat-now={int(u.get('iat', 0)) - int(time.time())}s exp-now={int(u.get('exp', 0)) - int(time.time())}s"
        except Exception:
            hint = ""
        print(f"[auth] ID Token 검증 실패: {type(e).__name__}: {e}{hint}", flush=True)
        raise LoginError(f"ID Token 검증에 실패했습니다. ({type(e).__name__}: {e}){hint}")
    if claims.get("nonce") != tx["n"]:
        raise LoginError("nonce 검증에 실패했습니다. 다시 시도하세요.")
    try:
        info = _userinfo(tok["access_token"])
    except Exception:
        raise LoginError("사용자 정보를 가져오지 못했습니다.")
    if info.get("sub") != claims.get("sub"):
        raise LoginError("사용자 정보가 일치하지 않습니다.")
    email = info.get("email") or claims.get("email") or ""
    if not allowed(email):
        if not (_csv("WORKS_ALLOWED_DOMAINS") or _csv("WORKS_ALLOWED_EMAILS")):
            raise LoginError("서버에 허용 계정(WORKS_ALLOWED_DOMAINS/EMAILS)이 설정되지 않았습니다. "
                             f"로그인된 계정은 {email or info.get('sub')} 입니다. 이 계정의 도메인(@ 뒤)을 .env의 "
                             "WORKS_ALLOWED_DOMAINS에 넣고 서버를 다시 시작하세요.")
        raise LoginError(f"접속 권한이 없는 계정입니다: {email or info.get('sub')}")
    return {"id": info.get("sub"), "email": email, "name": info.get("name") or email}
