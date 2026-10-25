"""지식 소스: 회사 표준 문서.

데이터 플랫폼 구축 전까지는 LocalLlmsTxtSource(로컬 llms.txt + 마크다운 파일)를 쓴다.
데이터 플랫폼이 생기면 같은 메서드(list_docs / index_text / get / search)를 가진 소스를 만들어
get_source() 만 바꾸면 된다. 등급(classification) 기반 접근 통제는 소스 바깥 정책(policy)과 함께 여기서 처리한다.
"""
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import KNOWLEDGE_DIR
from .db import User
from .policy import CLEARANCE_LABELS, can_read_classification


class DocNotFound(KeyError):
    pass


class DocAccessDenied(PermissionError):
    def __init__(self, doc: "DocMeta"):
        super().__init__(doc.id)
        self.doc = doc


@dataclass
class DocMeta:
    id: str
    title: str
    section: str
    description: str
    classification: str
    owner: str
    version: str
    updated: str

    def to_dict(self) -> dict:
        return asdict(self)


_LINK = re.compile(r"^-\s*\[(?P<title>[^\]]+)\]\((?P<path>[^)]+)\)\s*:?\s*(?P<desc>.*)$")


def _split_frontmatter(raw: str) -> tuple[dict, str]:
    if not raw.startswith("---"):
        return {}, raw
    _, fm, body = raw.split("---", 2)
    meta = {}
    for line in fm.strip().splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, body.lstrip()


class LocalLlmsTxtSource:
    """llms.txt 를 인덱스로 쓰는 로컬 문서 소스. 파일이 작으므로 호출마다 다시 읽는다(수정 즉시 반영)."""

    def __init__(self, root: Path):
        self.root = root

    def _load(self) -> tuple[str, str, list[tuple[DocMeta, Path]]]:
        title, summary, section = "", "", ""
        docs: list[tuple[DocMeta, Path]] = []
        for line in (self.root / "llms.txt").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("# ") and not title:
                title = line[2:]
            elif line.startswith("> ") and not summary:
                summary = line[2:]
            elif line.startswith("## "):
                section = line[3:]
            elif m := _LINK.match(line):
                path = (self.root / m["path"]).resolve()
                if self.root.resolve() not in path.parents or not path.is_file():
                    continue  # 폴더 밖 경로나 없는 파일은 무시
                fm, _ = _split_frontmatter(path.read_text(encoding="utf-8"))
                docs.append((DocMeta(
                    id=path.stem,
                    title=m["title"],
                    section=section,
                    description=m["desc"],
                    classification=fm.get("classification", "confidential"),
                    owner=fm.get("owner", ""),
                    version=fm.get("version", ""),
                    updated=fm.get("updated", ""),
                ), path))
        return title, summary, docs

    def list_docs(self, user: User) -> list[DocMeta]:
        return [d for d, _ in self._load()[2] if can_read_classification(user, d.classification)]

    def index_text(self, user: User) -> str:
        """사용자가 열람할 수 있는 문서만 담은 llms.txt 를 만든다."""
        title, summary, docs = self._load()
        visible = [d for d, _ in docs if can_read_classification(user, d.classification)]
        hidden = len(docs) - len(visible)
        lines = [f"# {title}", "", f"> {summary}", ""]
        lines.append(f"열람 등급: {CLEARANCE_LABELS.get(user.clearance, user.clearance)}"
                     + (f" (권한 밖 문서 {hidden}건은 표시하지 않음)" if hidden else ""))
        section = None
        for d in visible:
            if d.section != section:
                section = d.section
                lines += ["", f"## {section}"]
            lines.append(f"- [{d.title}]({d.id}): {d.description} (등급: {CLEARANCE_LABELS.get(d.classification, d.classification)})")
        return "\n".join(lines) + "\n"

    def get(self, doc_id: str, user: User) -> tuple[DocMeta, str]:
        for meta, path in self._load()[2]:
            if meta.id.lower() == doc_id.strip().lower():
                if not can_read_classification(user, meta.classification):
                    raise DocAccessDenied(meta)
                return meta, _split_frontmatter(path.read_text(encoding="utf-8"))[1]
        raise DocNotFound(doc_id)

    def search(self, query: str, user: User, limit: int = 5) -> list[dict]:
        terms = [t.lower() for t in query.split() if t.strip()]
        results = []
        for meta, path in self._load()[2]:
            if not can_read_classification(user, meta.classification):
                continue
            body = _split_frontmatter(path.read_text(encoding="utf-8"))[1]
            haystack_title = f"{meta.title} {meta.description}".lower()
            lower = body.lower()
            score = sum(haystack_title.count(t) * 3 + lower.count(t) for t in terms)
            if score == 0:
                continue
            pos = min((lower.find(t) for t in terms if t in lower), default=0)
            snippet = re.sub(r"\s+", " ", body[max(0, pos - 60): pos + 160]).strip()
            results.append({"id": meta.id, "title": meta.title, "classification": meta.classification,
                            "score": score, "snippet": snippet})
        return sorted(results, key=lambda r: -r["score"])[:limit]


def get_source() -> LocalLlmsTxtSource:
    return LocalLlmsTxtSource(KNOWLEDGE_DIR)
