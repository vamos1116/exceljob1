"""보고서 출력: xlsx / docx / pdf / hwpx. 세 개의 표 구조는 기존 한글 보고서와 동일."""
import io
import zipfile
from xml.sax.saxutils import escape

HEAD_NUM = ["합계", "심층", "자체A", "자체B", "외부 원고", "요청 (광고)"]
KEYS = ["total", "deep", "selfa", "selfb", "ext", "req"]


def _nums(d):
    return [d[k] for k in KEYS]


def tables(rep: dict) -> list[dict]:
    """[{title, header, rows, bold:set(row idx)}]"""
    L = rep["label"]
    rows, bold = [], set()
    for g in rep["reporters"]:
        for r in g["rows"]:
            rows.append([r["name"], g["dept"]] + _nums(r))
        bold.add(len(rows))
        rows.append([f"{g['dept']} 합계", ""] + _nums(g["sum"]))
    bold.add(len(rows))
    rows.append(["전체 합계", ""] + _nums(rep["grand"]))
    t1 = {"title": f"기자별 기사 생산현황({L})", "header": ["기자명", "부서"] + HEAD_NUM, "rows": rows,
          "bold": bold, "widths": [2, 2, 1, 1, 1, 1, 1.3, 1.3]}

    rows2 = [[f"{d['dept']}({d['headcount']})"] + _nums(d) for d in rep["depts"]]
    rows2.append([f"합계({rep['dept_total']['headcount']})"] + _nums(rep["dept_total"]))
    t2 = {"title": f"부서별 기사 생산현황({L})", "header": ["부서(인원수)"] + HEAD_NUM, "rows": rows2,
          "bold": {len(rows2) - 1}, "widths": [3, 1, 1, 1, 1, 1.3, 1.3]}

    rows3 = [[c["category"]] + _nums(c) for c in rep["categories"]]
    rows3.append(["전체"] + _nums(rep["cat_total"]))
    t3 = {"title": f"카테고리별 기사 생산현황({L})", "header": ["카테고리"] + HEAD_NUM[:5] + ["요청"], "rows": rows3,
          "bold": {len(rows3) - 1}, "widths": [3, 1, 1, 1, 1, 1.3, 1.3]}
    return [t1, t2, t3]


# ---------------- xlsx ----------------
def to_xlsx(rep) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="888888")
    for t, name in zip(tables(rep), ["기자별", "부서별", "카테고리별"]):
        ws = wb.create_sheet(name)
        ws["A1"] = t["title"]
        ws["A1"].font = Font(bold=True, size=14)
        ws.append([])
        ws.append(t["header"])
        for c in ws[3]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="E7E6E6")
        for i, r in enumerate(t["rows"]):
            ws.append(r)
            if i in t["bold"]:
                for c in ws[ws.max_row]:
                    c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=3):
            for c in row:
                c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                c.alignment = Alignment(horizontal="left" if c.column <= (2 if name == "기자별" else 1) else "center")
        for i, w in enumerate(t["widths"], 1):
            ws.column_dimensions[chr(64 + i)].width = 9 * w + 6
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


# ---------------- docx ----------------
def to_docx(rep) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    d = Document()
    st = d.styles["Normal"]
    st.font.name = "맑은 고딕"
    st.font.size = Pt(9)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    sec = d.sections[0]
    sec.left_margin = sec.right_margin = Cm(1.8)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    for n, t in enumerate(tables(rep)):
        if n:
            d.add_page_break()
        p = d.add_paragraph()
        r = p.add_run(t["title"])
        r.bold = True
        r.font.size = Pt(13)
        tb = d.add_table(rows=1, cols=len(t["header"]))
        tb.style = "Table Grid"
        tb.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, h in enumerate(t["header"]):
            c = tb.rows[0].cells[i]
            c.text = ""
            run = c.paragraphs[0].add_run(h)
            run.bold = True
            c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        for ri, row in enumerate(t["rows"]):
            cells = tb.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = ""
                run = cells[i].paragraphs[0].add_run(str(v))
                run.bold = ri in t["bold"]
                if i >= (2 if len(t["header"]) == 8 else 1):
                    cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


# ---------------- pdf ----------------
def to_pdf(rep) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle
    import os
    cands = {  # (일반, 굵게) — Windows / Linux(fonts-nanum)
        "win": ("C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf"),
        "nanum": ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
    }
    for reg, bold in cands.values():
        if os.path.exists(reg):
            pdfmetrics.registerFont(TTFont("KR", reg))
            pdfmetrics.registerFont(TTFont("KRB", bold if os.path.exists(bold) else reg))
            break
    else:
        raise RuntimeError("PDF용 한글 폰트를 찾을 수 없습니다.")
    b = io.BytesIO()
    doc = SimpleDocTemplate(b, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm)
    ts = ParagraphStyle("t", fontName="KRB", fontSize=13, leading=18, spaceAfter=6)
    story = []
    for n, t in enumerate(tables(rep)):
        if n:
            story.append(PageBreak())
        story.append(Paragraph(t["title"], ts))
        data = [t["header"]] + [[str(v) for v in r] for r in t["rows"]]
        tot = sum(t["widths"])
        tb = Table(data, colWidths=[17.4 * cm * w / tot for w in t["widths"]], repeatRows=1)
        style = [("FONT", (0, 0), (-1, -1), "KR", 8.5), ("FONT", (0, 0), (-1, 0), "KRB", 8.5),
                 ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E7E6E6")),
                 ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
        for i in t["bold"]:
            style += [("FONT", (0, i + 1), (-1, i + 1), "KRB", 8.5), ("BACKGROUND", (0, i + 1), (-1, i + 1), colors.HexColor("#F3F3F3"))]
        tb.setStyle(TableStyle(style))
        story.append(tb)
    doc.build(story)
    return b.getvalue()


# ---------------- hwpx (OWPML 최소 구현) ----------------
NS = ('xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
      'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
      'xmlns:hp10="http://www.hancom.co.kr/hwpml/2016/paragraph" '
      'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
      'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
      'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" '
      'xmlns:hhs="http://www.hancom.co.kr/hwpml/2011/history" '
      'xmlns:hm="http://www.hancom.co.kr/hwpml/2011/master-page" '
      'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf" '
      'xmlns:dc="http://purl.org/dc/elements/1.1/" '
      'xmlns:opf="http://www.idpf.org/2007/opf/" '
      'xmlns:ooxmlchart="http://www.hancom.co.kr/hwpml/2016/ooxmlchart" '
      'xmlns:hwpunitchar="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar" '
      'xmlns:epub="http://www.idpf.org/2007/ops" '
      'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"')

PAGE_W, PAGE_H, MARG = 59528, 84186, 5100          # A4 (1/7200 inch 단위)
BODY_W = PAGE_W - 2 * MARG
ROW_H = 1500


def _fontfaces():
    f = ""
    for lang in ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER"):
        f += (f'<hh:fontface lang="{lang}" fontCnt="1"><hh:font id="0" face="맑은 고딕" type="TTF" isEmbedded="0"/></hh:fontface>')
    return f'<hh:fontfaces itemCnt="7">{f}</hh:fontfaces>'


def _charpr(i, h, bold):
    b = "<hh:bold/>" if bold else ""
    return (f'<hh:charPr id="{i}" height="{h}" textColor="#000000" shadeColor="none" useFontSpace="0" useKerning="0" '
            f'symMark="NONE" borderFillIDRef="2"><hh:fontRef hangul="0" latin="0" hanja="0" japanese="0" other="0" symbol="0" user="0"/>'
            f'<hh:ratio hangul="100" latin="100" hanja="100" japanese="100" other="100" symbol="100" user="100"/>'
            f'<hh:spacing hangul="0" latin="0" hanja="0" japanese="0" other="0" symbol="0" user="0"/>'
            f'<hh:relSz hangul="100" latin="100" hanja="100" japanese="100" other="100" symbol="100" user="100"/>'
            f'<hh:offset hangul="0" latin="0" hanja="0" japanese="0" other="0" symbol="0" user="0"/>{b}</hh:charPr>')


def _parapr(i, align):
    return (f'<hh:paraPr id="{i}" tabPrIDRef="0" condense="0" fontLineHeight="0" snapToGrid="1" suppressLineNumbers="0" checked="0">'
            f'<hh:align horizontal="{align}" vertical="BASELINE"/><hh:heading type="NONE" idRef="0" level="0"/>'
            f'<hh:breakSetting breakLatinWord="KEEP_WORD" breakNonLatinWord="KEEP_WORD" widowOrphan="0" keepWithNext="0" keepLines="0" pageBreakBefore="0" lineWrap="BREAK"/>'
            f'<hh:autoSpacing eAsianEng="0" eAsianNum="0"/>'
            f'<hh:margin><hc:intent value="0" unit="HWPUNIT"/><hc:left value="0" unit="HWPUNIT"/><hc:right value="0" unit="HWPUNIT"/><hc:prev value="0" unit="HWPUNIT"/><hc:next value="0" unit="HWPUNIT"/></hh:margin>'
            f'<hh:lineSpacing type="PERCENT" value="130" unit="HWPUNIT"/>'
            f'<hh:border borderFillIDRef="2" offsetLeft="0" offsetRight="0" offsetTop="0" offsetBottom="0" connect="0" ignoreMargin="0"/></hh:paraPr>')


def _borderfill(i, line, fill=None):
    side = lambda n: f'<hh:{n} type="{line}" width="0.12 mm" color="#000000"/>'
    f = f'<hc:fillBrush><hc:winBrush faceColor="{fill}" hatchColor="#999999" alpha="0"/></hc:fillBrush>' if fill else ""
    return (f'<hh:borderFill id="{i}" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
            f'<hh:slash type="NONE" Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
            f'{side("leftBorder")}{side("rightBorder")}{side("topBorder")}{side("bottomBorder")}'
            f'<hh:diagonal type="NONE" width="0.1 mm" color="#000000"/>{f}</hh:borderFill>')


def _header():
    # charPr: 0 본문 9pt, 1 본문 굵게, 2 제목 13pt 굵게 / paraPr: 0 왼쪽, 1 가운데
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><hh:head {NS} version="1.4" secCnt="1">'
            '<hh:beginNum page="1" footnote="1" endnote="1" pic="1" tbl="1" equation="1"/>'
            '<hh:refList>' + _fontfaces() +
            '<hh:borderFills itemCnt="3">' + _borderfill(1, "NONE") + _borderfill(2, "SOLID") + _borderfill(3, "SOLID", "#E7E6E6") + '</hh:borderFills>'
            '<hh:charProperties itemCnt="3">' + _charpr(0, 900, False) + _charpr(1, 900, True) + _charpr(2, 1300, True) + '</hh:charProperties>'
            '<hh:tabProperties itemCnt="1"><hh:tabPr id="0" autoTabLeft="0" autoTabRight="0"/></hh:tabProperties>'
            '<hh:paraProperties itemCnt="2">' + _parapr(0, "LEFT") + _parapr(1, "CENTER") + '</hh:paraProperties>'
            '<hh:styles itemCnt="1"><hh:style id="0" type="PARA" name="바탕글" engName="Normal" paraPrIDRef="0" charPrIDRef="0" nextStyleIDRef="0" langID="1042" lockForm="0"/></hh:styles>'
            '</hh:refList><hh:compatibleDocument targetProgram="HWP201X"><hh:layoutCompatibility/></hh:compatibleDocument>'
            '<hh:docOption><hh:linkinfo path="" pageInherit="0" footnoteInherit="0"/></hh:docOption>'
            '</hh:head>')


_uid = [1000]


def _id():
    _uid[0] += 1
    return _uid[0]


def _p(text, char=0, para=0, extra=""):
    return (f'<hp:p id="{_id()}" paraPrIDRef="{para}" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
            f'<hp:run charPrIDRef="{char}">{extra}<hp:t>{escape(str(text))}</hp:t></hp:run></hp:p>')


def _secpr():
    return (f'<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" tabStop="8000" tabStopVal="4000" tabStopUnit="HWPUNIT" '
            f'outlineShapeIDRef="0" memoShapeIDRef="0" textVerticalWidthHead="0" masterPageCnt="0">'
            f'<hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/><hp:startNum pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/>'
            f'<hp:visibility hideFirstHeader="0" hideFirstFooter="0" hideFirstMasterPage="0" border="SHOW_ALL" fill="SHOW_ALL" hideFirstPageNum="0" hideFirstEmptyLine="0" showLineNumber="0"/>'
            f'<hp:lineNumberShape restartType="0" countBy="0" distance="0" startNumber="0"/>'
            f'<hp:pagePr landscape="WIDELY" width="{PAGE_W}" height="{PAGE_H}" gutterType="LEFT_ONLY">'
            f'<hp:margin header="2800" footer="2800" gutter="0" left="{MARG}" right="{MARG}" top="5100" bottom="5100"/></hp:pagePr>'
            f'<hp:footNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" supscript="0"/><hp:noteLine length="-1" type="SOLID" width="0.12 mm" color="#000000"/><hp:noteSpacing betweenNotes="283" belowLine="567" aboveLine="850"/><hp:numbering type="CONTINUOUS" newNum="1"/><hp:placement place="EACH_COLUMN" beneathText="0"/></hp:footNotePr>'
            f'<hp:endNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" supscript="0"/><hp:noteLine length="14692344" type="SOLID" width="0.12 mm" color="#000000"/><hp:noteSpacing betweenNotes="0" belowLine="567" aboveLine="850"/><hp:numbering type="CONTINUOUS" newNum="1"/><hp:placement place="END_OF_DOCUMENT" beneathText="0"/></hp:endNotePr>'
            f'</hp:secPr>')


def _table(t) -> str:
    cols = len(t["header"])
    tot = sum(t["widths"])
    ws = [int(BODY_W * w / tot) for w in t["widths"]]
    rows = [t["header"]] + [[str(v) for v in r] for r in t["rows"]]
    n = len(rows)
    trs = ""
    for ri, row in enumerate(rows):
        head = ri == 0
        is_bold = head or (ri - 1) in t["bold"]
        tcs = ""
        for ci, v in enumerate(row):
            left = ci < (2 if cols == 8 else 1)
            para = 0 if (left and not head) else 1
            bf = 3 if head else 2
            tcs += (f'<hp:tc name="" header="{1 if head else 0}" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="{bf}">'
                    f'<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
                    f'{_p(v, 1 if is_bold else 0, para)}</hp:subList>'
                    f'<hp:cellAddr colAddr="{ci}" rowAddr="{ri}"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
                    f'<hp:cellSz width="{ws[ci]}" height="{ROW_H}"/><hp:cellMargin left="141" right="141" top="141" bottom="141"/></hp:tc>')
        trs += f"<hp:tr>{tcs}</hp:tr>"
    tbl = (f'<hp:tbl id="{_id()}" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" '
           f'pageBreak="CELL" repeatHeader="1" rowCnt="{n}" colCnt="{cols}" cellSpacing="0" borderFillIDRef="2" noAdjust="0">'
           f'<hp:sz width="{sum(ws)}" widthRelTo="ABSOLUTE" height="{ROW_H * n}" heightRelTo="ABSOLUTE" protect="0"/>'
           f'<hp:pos treatAsChar="0" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
           f'<hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:inMargin left="141" right="141" top="141" bottom="141"/>{trs}</hp:tbl>')
    return (f'<hp:p id="{_id()}" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
            f'<hp:run charPrIDRef="0">{tbl}<hp:t></hp:t></hp:run></hp:p>')


def to_hwpx(rep) -> bytes:
    _uid[0] = 1000
    body, first = "", True
    for n, t in enumerate(tables(rep)):
        extra = _secpr() if first else ""
        first = False
        title = _p(t["title"], 2, 0, extra)
        if n:
            title = title.replace('pageBreak="0"', 'pageBreak="1"', 1)
        body += title + _table(t) + _p("", 0, 0)
    section = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><hs:sec {NS}>{body}</hs:sec>'
    hpf = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><opf:package {NS} version="" unique-identifier="" id="">'
           f'<opf:metadata><opf:title>기사 생산현황</opf:title><opf:language>ko</opf:language></opf:metadata>'
           f'<opf:manifest><opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>'
           f'<opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>'
           f'<opf:item id="settings" href="settings.xml" media-type="application/xml"/></opf:manifest>'
           f'<opf:spine><opf:itemref idref="header" linear="yes"/><opf:itemref idref="section0" linear="yes"/></opf:spine></opf:package>')
    container = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf">'
                 '<ocf:rootfiles><ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/></ocf:rootfiles></ocf:container>')
    version = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" '
               'tagetApplication="WORDPROCESSOR" major="5" minor="1" micro="0" buildNumber="0" os="1" xmlVersion="1.4" application="HWPX" appVersion="1, 0, 0, 0"/>')
    settings = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><ha:HWPApplicationSetting xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
                'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"><ha:CaretPosition listIDRef="0" paraIDRef="0" pos="0"/></ha:HWPApplicationSetting>')
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/hwp+zip", compress_type=zipfile.ZIP_STORED)
        for name, data in (("version.xml", version), ("settings.xml", settings), ("META-INF/container.xml", container),
                           ("Contents/content.hpf", hpf), ("Contents/header.xml", _header()), ("Contents/section0.xml", section)):
            z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
    return b.getvalue()
