"""MOCK 데이터 플랫폼의 문서 저장소: 컬렉션, 업로드, 본문 추출, 조각(chunk) 색인, 키워드 검색.

- 기본 문서(seed)는 data_platform_seed/<컬렉션>/*.md 에서 읽는다 (frontmatter: title, classification, departments).
- 업로드 문서는 data_platform_store/ 에 저장한다 (uploads.json + files/). 재시작해도 남는다.
- 권한 판단(누가 읽고 올릴 수 있나)은 data_platform.py 가 하고, 여기서는 저장·검색만 한다.
"""
import io
import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED_DIR = HERE / "data_platform_seed"
STORE_DIR = Path(os.getenv("MOCK_DP_STORE_DIR") or HERE / "data_platform_store")  # 테스트는 다른 폴더를 쓴다
UPLOADS_FILE = STORE_DIR / "uploads.json"
ALLOWED_EXT = {".txt", ".md", ".pdf", ".docx"}
MAX_FILE_BYTES = 5 * 1024 * 1024
CHUNK_CHARS = 600

_lock = threading.Lock()


# ---------- 본문 추출 · 조각 ----------

def extract_text(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError(f"지원하지 않는 형식입니다: {ext or '(확장자 없음)'} (txt, md, pdf, docx)")
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    if ext == ".docx":
        import docx
        return "\n\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    return data.decode("utf-8-sig", errors="replace")


def split_frontmatter(text: str) -> tuple[dict, str]:
    meta: dict = {}
    if text.startswith("---"):
        head, _, body = text[3:].partition("\n---")
        for line in head.strip().splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
        text = body.lstrip("-\n")
    return meta, text


def chunk(text: str) -> list[dict]:
    """문단을 모아 CHUNK_CHARS 안팎의 조각으로 나눈다. 조각마다 가장 가까운 제목(section)을 붙인다."""
    chunks, buf, section = [], [], ""
    for para in re.split(r"\n\s*\n", text.strip()):
        para = para.strip()
        if not para:
            continue
        heading = re.match(r"^#{1,6}\s+(.+)", para)
        if heading and buf:
            chunks.append({"section": section, "text": "\n\n".join(buf)})
            buf = []
        if heading:
            section = heading.group(1).splitlines()[0].strip()
        if buf and sum(len(b) for b in buf) + len(para) > CHUNK_CHARS:
            chunks.append({"section": section, "text": "\n\n".join(buf)})
            buf = []
        buf.append(para)
    if buf:
        chunks.append({"section": section, "text": "\n\n".join(buf)})
    return chunks


def _terms(q: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"[0-9A-Za-z가-힣]{2,}", q.lower())))


def _term_hits(term: str, text: str) -> int:
    # 한국어 조사·어미를 따로 분석하지 않으므로 뒤에서부터 줄여 가며 찾는다 (신고해야 → 신고해 → 신고)
    for end in range(len(term), 1, -1):
        n = text.count(term[:end])
        if n:
            return n * end / len(term)
    return 0


def score(q: str, title: str, text: str) -> float:
    body, head = text.lower(), title.lower()
    return sum(_term_hits(t, body) + 2 * _term_hits(t, head) for t in _terms(q))


# ---------- 저장소 ----------

class DocStore:
    def __init__(self):
        self.collections: dict[str, dict] = {}
        self.docs: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        for c in json.loads((SEED_DIR / "collections.json").read_text(encoding="utf-8")):
            self.collections[c["id"]] = c
            for path in sorted((SEED_DIR / c["id"]).glob("*.md")):
                meta, body = split_frontmatter(path.read_text(encoding="utf-8"))
                heading = re.search(r"^#\s+(.+)$", body, re.M)
                title = meta.get("title") or (heading.group(1).strip() if heading else path.stem)
                self._add({"doc_id": path.stem, "collection": c["id"], "title": title,
                           "classification": meta.get("classification", "confidential"),
                           "departments": [d.strip() for d in meta.get("departments", "").split(",") if d.strip()] or None,
                           "owner": meta.get("owner"), "uploaded_by": None, "uploaded_at": meta.get("updated"),
                           "source": "seed", "filename": path.name, "text": body})
        if UPLOADS_FILE.exists():
            for d in json.loads(UPLOADS_FILE.read_text(encoding="utf-8")):
                self._add(d)

    def _add(self, doc: dict) -> dict:
        doc["chunks"] = chunk(doc["text"])
        self.docs[doc["doc_id"]] = doc
        return doc

    def _save_uploads(self) -> None:
        STORE_DIR.mkdir(exist_ok=True)
        rows = [{k: v for k, v in d.items() if k != "chunks"} for d in self.docs.values() if d["source"] == "upload"]
        UPLOADS_FILE.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    def add_upload(self, *, collection: str, title: str, classification: str, departments: list[str] | None,
                   uploaded_by: str, filename: str, data: bytes) -> dict:
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"파일이 너무 큽니다 (최대 {MAX_FILE_BYTES // 1024 // 1024}MB)")
        text = extract_text(filename, data)
        if filename.lower().endswith(".md"):
            text = split_frontmatter(text)[1]
        if not text.strip():
            raise ValueError("파일에서 글자를 추출하지 못했습니다 (스캔 이미지 PDF 는 지원하지 않음)")
        with _lock:
            n = 1 + max([int(d["doc_id"][3:]) for d in self.docs.values() if d["doc_id"].startswith("UP-")] or [0])
            doc_id = f"UP-{n:04d}"
            (STORE_DIR / "files").mkdir(parents=True, exist_ok=True)
            (STORE_DIR / "files" / f"{doc_id}{Path(filename).suffix.lower()}").write_bytes(data)
            doc = self._add({"doc_id": doc_id, "collection": collection, "title": title, "classification": classification,
                             "departments": departments or None, "owner": None, "uploaded_by": uploaded_by,
                             "uploaded_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "source": "upload",
                             "filename": filename, "text": text})
            self._save_uploads()
        return doc

    def delete(self, doc_id: str) -> dict:
        with _lock:
            doc = self.docs.pop(doc_id)
            for f in (STORE_DIR / "files").glob(f"{doc_id}.*"):
                f.unlink()
            self._save_uploads()
        return doc

    def search(self, q: str, docs: list[dict], limit: int) -> list[dict]:
        """docs(이미 권한으로 거른 문서) 안에서 조각 단위로 점수를 매겨 상위 limit 개."""
        hits = []
        for d in docs:
            for i, c in enumerate(d["chunks"]):
                s = score(q, f"{d['title']} {c['section']}", c["text"])
                if s > 0:
                    hits.append((s, d, i, c))
        hits.sort(key=lambda h: -h[0])
        return [{"doc_id": d["doc_id"], "title": d["title"], "collection": d["collection"],
                 "classification": d["classification"], "section": c["section"], "chunk": i, "score": round(s, 2),
                 "text": c["text"]} for s, d, i, c in hits[:limit]]
