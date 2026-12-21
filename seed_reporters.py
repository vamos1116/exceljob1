"""11월 한글 보고서에 있던 기자-부서 목록을 초기 데이터로 등록한다. (이미 있으면 갱신)"""
from app.db import conn

DATA = {
    "사회2부": "안희용 신승남 강시일 문정화 김형규 김웅희 남동해 김일기 임경성 박완훈 김진욱 류성욱 박웅호 이홍섭 강인철 김주은 손달희 이임철 김산희 이희대 황태진 권용갑 이종규 김석현 신준민",
    "사회부": "김명규 권종민 신헌호 김정원 이석수 김도경 김진홍 김용국 김재호 배철한",
    "정치부": "송태섭 이혜림 이영란 조영진",
    "경제부": "김명환 서고은 박수연 이규현 김나영",
    "문체부": "박준우",
    "편집국": "김상진",
    "산업팀": "이제상",
}
with conn() as c:
    n = 0
    for dept, names in DATA.items():
        for name in names.split():
            c.execute("INSERT INTO reporter_dept(reporter,dept,start_date) VALUES(?,?,'2000-01-01') "
                      "ON CONFLICT(reporter,start_date) DO UPDATE SET dept=excluded.dept", [name, dept])
            n += 1
print(n, "명 등록")
