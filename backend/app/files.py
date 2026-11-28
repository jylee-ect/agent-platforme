"""답변 내용으로 Word(docx)·Excel(xlsx) 파일 만들기.

에이전트(모델)가 파일 도구(tools/file_tools.py)에 '구조화된 내용(spec)'을 넘기면 그 spec 을 저장해 두고,
사용자가 내려받을 때 이 모듈이 파일을 만든다. 파일 바이트를 보관하지 않으므로 대화 기록과 같은 수준의 데이터만 남는다.

docx spec: {"title", "sections": [{"heading", "paragraphs": [str], "bullets": [str], "table": {"columns", "rows"}}]}
xlsx spec: {"sheets": [{"name", "columns": [str], "rows": [[값]]}]}
"""
import io
import re

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
MAX_SECTIONS, MAX_ROWS, MAX_SHEETS, MAX_CELL = 60, 5000, 10, 32000
FONT = "맑은 고딕"
DRAFT_NOTE = "이 문서는 AI 가 대화 내용을 바탕으로 만든 초안입니다. 중요한 내용은 원문이나 담당자 확인 후 사용하세요."


def safe_filename(name: str, ext: str) -> str:
    """파일 이름에 쓸 수 없는 문자를 빼고 확장자를 붙인다."""
    base = str(name or "").strip()
    if base.lower().endswith(f".{ext}"):
        base = base[: -len(ext) - 1]
    base = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", base)
    base = re.sub(r"\s+", " ", base).strip(" .")[:80] or "문서"
    return f"{base}.{ext}"


def _cell(value):
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)[:MAX_CELL]


def _rows(rows) -> list[list]:
    return [[_cell(v) for v in (r if isinstance(r, list) else [r])] for r in (rows or [])[:MAX_ROWS]]


def validate(kind: str, spec: dict) -> dict:
    """모델이 넘긴 내용을 정리한다 (빠진 값·잘못된 형태는 고치고, 쓸 수 없으면 ValueError)."""
    if kind == "docx":
        title = str(spec.get("title") or "").strip()
        if not title:
            raise ValueError("문서 제목(title)이 필요합니다")
        sections = []
        for s in (spec.get("sections") or [])[:MAX_SECTIONS]:
            if not isinstance(s, dict):
                s = {"paragraphs": [str(s)]}
            table = s.get("table") if isinstance(s.get("table"), dict) else None
            sections.append({
                "heading": str(s.get("heading") or "").strip(),
                "paragraphs": [str(p) for p in (s.get("paragraphs") or []) if str(p).strip()],
                "bullets": [str(b) for b in (s.get("bullets") or []) if str(b).strip()],
                "table": {"columns": [str(c) for c in table.get("columns") or []], "rows": _rows(table.get("rows"))}
                if table and table.get("columns") else None,
            })
        if not sections:
            raise ValueError("본문(sections)이 비어 있습니다")
        return {"title": title, "sections": sections}
    if kind == "xlsx":
        sheets = []
        for s in (spec.get("sheets") or [])[:MAX_SHEETS]:
            columns = [str(c) for c in (s.get("columns") or [])]
            if not columns:
                raise ValueError(f"시트 '{s.get('name')}' 의 열 이름(columns)이 비어 있습니다")
            sheets.append({"name": str(s.get("name") or f"Sheet{len(sheets) + 1}"), "columns": columns,
                           "rows": _rows(s.get("rows"))})
        if not sheets:
            raise ValueError("시트(sheets)가 비어 있습니다")
        return {"sheets": sheets}
    raise ValueError(f"지원하지 않는 파일 종류: {kind}")


def render_docx(spec: dict) -> bytes:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = FONT, Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)  # 한글 글꼴
    for name in ("Title", "Heading 1", "Heading 2"):
        style = doc.styles[name]
        style.font.name = FONT
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
    doc.add_heading(spec["title"], level=0)
    for s in spec["sections"]:
        if s["heading"]:
            doc.add_heading(s["heading"], level=1)
        for p in s["paragraphs"]:
            doc.add_paragraph(p)
        for b in s["bullets"]:
            doc.add_paragraph(b, style="List Bullet")
        if s["table"]:
            cols = s["table"]["columns"]
            table = doc.add_table(rows=1, cols=len(cols))
            table.style = "Table Grid"
            for cell, text in zip(table.rows[0].cells, cols):
                cell.text = text
                for run in cell.paragraphs[0].runs:
                    run.bold = True
            for row in s["table"]["rows"]:
                cells = table.add_row().cells
                for i, value in enumerate(row[: len(cols)]):
                    cells[i].text = "" if value is None else str(value)
            doc.add_paragraph()
    note = doc.add_paragraph(DRAFT_NOTE)
    for run in note.runs:
        run.italic, run.font.size = True, Pt(8.5)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _sheet_name(name: str, used: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", " ", name).strip()[:31] or "Sheet"
    candidate, n = base, 2
    while candidate.lower() in used:
        suffix = f" ({n})"
        candidate, n = base[: 31 - len(suffix)] + suffix, n + 1
    used.add(candidate.lower())
    return candidate


def render_xlsx(spec: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    used: set = set()
    header_fill = PatternFill("solid", fgColor="DDE5F0")
    for s in spec["sheets"]:
        ws = wb.create_sheet(_sheet_name(s["name"], used))
        ws.append(s["columns"])
        for cell in ws[1]:
            cell.font, cell.fill = Font(bold=True, name=FONT), header_fill
            cell.alignment = Alignment(vertical="center")
        for row in s["rows"]:
            ws.append(row[: len(s["columns"])])
        for i, col in enumerate(s["columns"], 1):
            width = max([len(str(col))] + [len(str(r[i - 1])) for r in s["rows"] if len(r) >= i and r[i - 1] is not None])
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(8, width * 1.6 + 2))  # 한글은 폭이 넓음
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render(kind: str, spec: dict) -> bytes:
    return render_docx(spec) if kind == "docx" else render_xlsx(spec)
