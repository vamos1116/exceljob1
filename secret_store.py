"""OpenAI 키 암호화 보관 (Windows DPAPI).

- 키는 이 Windows 사용자 계정으로만 복호화되며, 파일을 다른 PC/계정으로 옮기면 열리지 않는다.
- 키를 채팅/코드/git에 쓰지 말고, 아래처럼 터미널에서 직접 입력(화면에 표시되지 않음):
      .venv\\Scripts\\python secret_store.py
"""
import ctypes
import getpass
import os
from ctypes import wintypes
from pathlib import Path

STORE = Path(__file__).resolve().parent / "data" / "openai.key.enc"
_ENTROPY = b"news-stats-app-v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(b: bytes):
    buf = ctypes.create_string_buffer(b, len(b))
    return _Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _crypt(data: bytes, protect: bool) -> bytes:
    inb, _k1 = _blob(data)
    ent, _k2 = _blob(_ENTROPY)
    out = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    args = (ctypes.byref(inb), None, ctypes.byref(ent), None, None, 0, ctypes.byref(out)) if protect else \
           (ctypes.byref(inb), None, ctypes.byref(ent), None, None, 0, ctypes.byref(out))
    if not fn(*args):
        raise OSError("DPAPI 처리 실패")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def save_key(key: str) -> None:
    STORE.parent.mkdir(exist_ok=True)
    STORE.write_bytes(_crypt(key.encode(), True))


def get_openai_key() -> str | None:
    """환경변수 OPENAI_API_KEY 우선, 없으면 암호화 파일에서 복호화."""
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"]
    if STORE.exists():
        return _crypt(STORE.read_bytes(), False).decode()
    return None


if __name__ == "__main__":
    k = getpass.getpass("새 OpenAI API 키 입력(표시되지 않음): ").strip()
    if not k.startswith("sk-"):
        raise SystemExit("키 형식이 아닙니다.")
    save_key(k)
    print("암호화하여 저장했습니다:", STORE)
