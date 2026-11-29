"""MOCK 데이터 플랫폼의 범용 테이블 저장소: 아무 컬럼의 테이블, CSV 올리기, 테이블·컬럼·행 권한, 읽기 전용 SQL.

- 테이블과 행은 data_platform_store/tables.db(SQLite)에 둔다. 행은 JSON 한 줄씩이라 컬럼을 자유롭게 바꿀 수 있다.
- 기본 테이블(seed)은 data_platform_seed/tables/tables.json + *.csv 에서 이름별로 한 번만 만든다
  (지운 기본 테이블은 되살리지 않고, tables.json 에 새로 추가한 기본 테이블은 다음 시작 때 생긴다).
- 조회(query)는 요청자에게 허용된 행·컬럼만 담은 임시 메모리 DB 를 만들어 그 위에서 SQL 을 실행한다.
  숨긴 컬럼과 걸러진 행은 그 DB 에 아예 없으므로 WHERE·집계로도 알아낼 수 없다.
- 누가 요청했는지(신원 검증)와 판단 기록은 data_platform.py 가 하고, 여기서는 저장·권한 적용·실행만 한다.

권한(policy) 형식
  access      : "all"(데이터 플랫폼에 등록된 모든 사용자) | "restricted"(allow 에 든 사용자·부서·역할만)
  allow       : {"users": [], "departments": [], "roles": []}
  row_filter  : {"mode": "none" | "department" | "owner", "column": 컬럼}
                department = 그 컬럼 값이 내 부서인 행만 / owner = 그 컬럼 값이 내 아이디·사번·이름인 행만
  columns     : {컬럼: "mask" | "hide"}   (없으면 그대로 보임. mask = 글자는 첫 글자만, 숫자는 빈 값)
  full_access : {"users": [], "departments": [], "roles": []}  — 행 필터·컬럼 제한 없이 전부 보는 사람 (테이블 조회도 허용)
IAM 역할 security_officer(보안 담당자)는 테이블마다 넣지 않아도 모든 테이블을 전체 열람한다 (FULL_ACCESS_ROLE).
"""
import csv
import io
import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from dp_docstore import SEED_DIR, STORE_DIR

DB_FILE = STORE_DIR / "tables.db"
SEED_TABLES_DIR = SEED_DIR / "tables"
NAME_RE = re.compile(r"^[^\W\d_]\w{0,39}$")  # 글자(한글 포함)로 시작, 글자·숫자·_ 만, 40자까지
TYPES = ("text", "number")
MAX_CSV_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000  # 테이블 1개
MAX_COLUMNS = 100
MAX_SQL_CHARS = 4000
MAX_RESULT_ROWS = 500
QUERY_SECONDS = 3.0
MAX_CELL_CHARS = 2000
NUMBER_RE = re.compile(r"^-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")
SCOPE_KEYS = ("users", "departments", "roles")
FULL_ACCESS_ROLE = "security_officer"  # 이 IAM 역할은 모든 서비스·테이블을 제한 없이 본다 (보안 점검용)
FIRST_SEED = ("voc_tickets", "site_equipment", "contracts")  # 기본 테이블을 이름별로 기록하기 전(값 '1')에 만들어진 저장소용

_lock = threading.Lock()


class TableError(ValueError):
    """입력이 잘못됨 (HTTP 4xx). status 로 종류를 알린다."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class QueryDenied(Exception):
    """권한 때문에 실행하지 않은 조회 (HTTP 403, 판단 기록에 deny 로 남긴다)."""

    def __init__(self, policy: str, reason: str):
        super().__init__(reason)
        self.policy, self.reason = policy, reason


# ---------- 이름 · 값 · 권한 정리 ----------

def check_name(name: str, what: str = "테이블") -> str:
    name = str(name or "").strip()
    if not NAME_RE.match(name) or name.lower().startswith("sqlite_"):
        raise TableError(f"{what} 이름 '{name}' 은(는) 쓸 수 없습니다 (글자로 시작, 글자·숫자·_ 만, 40자까지)")
    return name


def normalize_headers(headers: list[str]) -> tuple[list[str], dict[str, str]]:
    """CSV 머리글 → 컬럼 이름. 공백·기호는 _ 로 바꾸고 겹치면 번호를 붙인다. (이름들, {바뀐 이름: 원래 머리글})"""
    names, renamed = [], {}
    for i, raw in enumerate(headers, 1):
        base = re.sub(r"\W+", "_", str(raw or "").strip()).strip("_")[:40] or f"col{i}"
        if not re.match(r"[^\W\d_]", base):
            base = ("c_" + base)[:40]
        name, n = base, 2
        while name.lower() in (x.lower() for x in names):
            suffix = f"_{n}"
            name, n = base[: 40 - len(suffix)] + suffix, n + 1
        if name != str(raw or "").strip():
            renamed[name] = str(raw or "")
        names.append(name)
    return names, renamed


def is_number_text(value: str) -> bool:
    """숫자로 볼 글자인가. 0 으로 시작하는 값(전화번호·코드)은 글자로 둔다."""
    v = value.strip()
    return bool(NUMBER_RE.match(v)) and not re.match(r"^-?0\d", v)


def to_value(value, col: dict, where: str = ""):
    """컬럼 형식에 맞는 값. 빈 값은 None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if col["type"] == "number":
        if isinstance(value, bool):
            raise TableError(f"{where}{col['name']} 은(는) 숫자여야 합니다")
        if isinstance(value, (int, float)):
            return value
        text = str(value).strip()
        if not NUMBER_RE.match(text):
            raise TableError(f"{where}{col['name']} 은(는) 숫자여야 합니다 (받은 값: {text[:30]})")
        number = float(text.replace(",", ""))
        return int(number) if number.is_integer() and "." not in text else number
    return str(value).strip() if not isinstance(value, str) else value.strip()


def _scope(value) -> dict:
    value = value if isinstance(value, dict) else {}
    return {k: sorted({str(x).strip() for x in (value.get(k) or []) if str(x).strip()}) for k in SCOPE_KEYS}


def clean_policy(policy: dict | None, columns: list[dict]) -> dict:
    """권한을 정해진 형식으로 맞춘다. 없는 컬럼을 가리키는 설정은 버린다."""
    policy = policy if isinstance(policy, dict) else {}
    names = {c["name"] for c in columns}
    access = policy.get("access", "all")
    if access not in ("all", "restricted"):
        raise TableError("조회 허용(access)은 all 또는 restricted")
    rf = policy.get("row_filter") if isinstance(policy.get("row_filter"), dict) else {}
    mode = rf.get("mode") or "none"
    if mode not in ("none", "department", "owner"):
        raise TableError("행 필터(mode)는 none, department, owner 중 하나")
    column = rf.get("column") if mode != "none" else None
    if mode != "none" and column not in names:
        raise TableError(f"행 필터의 기준 컬럼 '{column or ''}' 이(가) 테이블에 없습니다 (기준 컬럼을 고르세요)")
    cols = {}
    for name, how in (policy.get("columns") or {}).items():
        if name in names and how in ("mask", "hide"):
            cols[name] = how
        elif name in names and how not in (None, "", "visible"):
            raise TableError(f"컬럼 '{name}' 의 표시 방식은 visible, mask, hide 중 하나")
    return {"access": access, "allow": _scope(policy.get("allow")), "row_filter": {"mode": mode, "column": column},
            "columns": cols, "full_access": _scope(policy.get("full_access"))}


def _in_scope(scope: dict, username: str, info: dict) -> bool:
    return (username in scope["users"] or (info.get("department") or "") in scope["departments"]
            or bool(set(info.get("roles") or []) & set(scope["roles"])))


def view_for(meta: dict, username: str, info: dict) -> dict | None:
    """이 사용자가 이 테이블에서 보는 범위. 조회할 수 없으면 None."""
    p = meta["policy"]
    full = _in_scope(p["full_access"], username, info) or FULL_ACCESS_ROLE in (info.get("roles") or [])
    if not full and p["access"] == "restricted" and not _in_scope(p["allow"], username, info):
        return None
    rf = p["row_filter"]
    return {"full": full,
            "hidden": [] if full else [c for c, how in p["columns"].items() if how == "hide"],
            "masked": [] if full else [c for c, how in p["columns"].items() if how == "mask"],
            "row_filter": None if full or rf["mode"] == "none" else (rf["mode"], rf["column"])}


def describe_view(view: dict) -> str:
    if view["full"]:
        return "전체 열람 (행·컬럼 제한 없음)"
    parts = []
    if view["row_filter"]:
        mode, column = view["row_filter"]
        parts.append(f"{column} 이(가) 내 부서인 행만" if mode == "department" else f"{column} 이(가) 본인인 행만")
    if view["masked"]:
        parts.append("마스킹: " + ", ".join(view["masked"]))
    if view["hidden"]:
        parts.append("숨김: " + ", ".join(view["hidden"]))
    return " · ".join(parts) or "제한 없음"


def mask_value(value):
    if value is None or isinstance(value, (int, float)):
        return None  # 숫자는 빈 값으로 (합계·평균에 섞이지 않게)
    text = str(value)
    return text[:1] + "***" if text else text


def row_visible(row: dict, view: dict, username: str, info: dict) -> bool:
    if not view["row_filter"]:
        return True
    mode, column = view["row_filter"]
    value = row.get(column)
    if value is None:
        return False
    if mode == "department":
        return str(value) == (info.get("department") or "")
    return str(value) in {username, str(info.get("employee_id") or ""), str(info.get("name") or "")} - {""}


def apply_view(row: dict, columns: list[dict], view: dict) -> dict:
    return {c["name"]: (mask_value(row.get(c["name"])) if c["name"] in view["masked"] else row.get(c["name"]))
            for c in columns if c["name"] not in view["hidden"]}


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _mentions(sql: str, name: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", sql, re.IGNORECASE) is not None


# ---------- CSV ----------

def parse_csv(data: bytes) -> tuple[list[str], list[list[str]]]:
    """(머리글, 행들). UTF-8(BOM 포함)·CP949(엑셀 한글)를 읽고, 구분자는 쉼표·탭·세미콜론 중에서 고른다."""
    if len(data) > MAX_CSV_BYTES:
        raise TableError(f"파일이 너무 큽니다 ({MAX_CSV_BYTES // 1024 // 1024}MB 까지)", 413)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp949")
        except UnicodeDecodeError:
            raise TableError("글자 인코딩을 읽을 수 없습니다 (UTF-8 또는 CP949 로 저장하세요)")
    first = next((line for line in text.splitlines() if line.strip()), "")
    if not first:
        raise TableError("빈 파일입니다")
    delimiter = max(",\t;", key=first.count) if any(d in first for d in ",\t;") else ","
    rows = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if any(cell.strip() for cell in r)]
    header, body = rows[0], rows[1:]
    if len(header) > MAX_COLUMNS:
        raise TableError(f"컬럼이 너무 많습니다 ({MAX_COLUMNS}개까지)")
    if len(body) > MAX_ROWS:
        raise TableError(f"행이 너무 많습니다 ({MAX_ROWS:,}행까지)")
    for i, r in enumerate(body, 2):
        if len(r) > len(header) and any(cell.strip() for cell in r[len(header):]):
            raise TableError(f"{i}번째 줄: 값이 머리글({len(header)}개)보다 많습니다")
    return header, [r[: len(header)] + [""] * (len(header) - len(r)) for r in body]


def infer_columns(names: list[str], rows: list[list[str]]) -> list[dict]:
    columns = []
    for i, name in enumerate(names):
        values = [r[i] for r in rows if r[i].strip()]
        numeric = bool(values) and all(is_number_text(v) for v in values)
        columns.append({"name": name, "type": "number" if numeric else "text", "description": ""})
    return columns


# ---------- 저장소 ----------

class TableStore:
    def __init__(self):
        STORE_DIR.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY COLLATE NOCASE, label TEXT, description TEXT,
                                                 columns TEXT, policy TEXT, source TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS data (rid INTEGER PRIMARY KEY AUTOINCREMENT, tbl TEXT COLLATE NOCASE, body TEXT);
                CREATE INDEX IF NOT EXISTS data_tbl ON data (tbl);
                CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
            """)
        self.seed()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(DB_FILE, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # ----- 기본 테이블 -----

    def seed(self) -> list[str]:
        """기본 테이블 중 아직 만든 적 없는 것만 만든다. 이름별로 한 번만 만들므로 지운 기본 테이블은 되살리지 않고,
        나중에 tables.json 에 추가된 기본 테이블은 다음 시작 때 생긴다. 새로 만든 테이블 이름을 돌려준다."""
        spec_file = SEED_TABLES_DIR / "tables.json"
        specs = json.loads(spec_file.read_text(encoding="utf-8")) if spec_file.exists() else []
        with self._db() as db:
            found = db.execute("SELECT value FROM kv WHERE key = 'seeded'").fetchone()
        value = found["value"] if found else "[]"
        done = set(FIRST_SEED if value == "1" else json.loads(value))
        made = []
        for spec in specs:
            if spec["name"] in done:
                continue
            done.add(spec["name"])
            if self.get(spec["name"], missing_ok=True):  # 같은 이름으로 직접 만든 테이블이 있으면 그대로 둔다
                continue
            self.import_csv(spec["name"], (SEED_TABLES_DIR / spec["file"]).read_bytes(), "create",
                            label=spec.get("label"), description=spec.get("description"), source="seed")
            self.update(spec["name"], columns=[{"name": k, "description": v}
                                              for k, v in (spec.get("column_descriptions") or {}).items()],
                        policy=spec.get("policy"))
            made.append(spec["name"])
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO kv VALUES ('seeded', ?)", (json.dumps(sorted(done), ensure_ascii=False),))
        return made

    def reset(self) -> None:
        """모든 테이블을 지우고 기본 테이블만 다시 만든다."""
        with _lock, self._db() as db:
            db.execute("DELETE FROM data")
            db.execute("DELETE FROM meta")
            db.execute("DELETE FROM kv WHERE key = 'seeded'")
        self.seed()

    # ----- 테이블 -----

    def _meta(self, row: sqlite3.Row, count: int | None = None) -> dict:
        meta = {"name": row["name"], "label": row["label"] or row["name"], "description": row["description"] or "",
                "columns": json.loads(row["columns"]), "policy": json.loads(row["policy"]), "source": row["source"],
                "updated_at": row["updated_at"]}
        if count is not None:
            meta["row_count"] = count
        return meta

    def catalog(self) -> list[dict]:
        with self._db() as db:
            counts = {name: n for name, n in db.execute("SELECT tbl, count(*) FROM data GROUP BY tbl")}
            return [self._meta(r, counts.get(r["name"], 0)) for r in db.execute("SELECT * FROM meta ORDER BY name")]

    def get(self, name: str, missing_ok: bool = False) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM meta WHERE name = ?", (name,)).fetchone()
            if row is None:
                if missing_ok:
                    return None
                raise TableError(f"없는 테이블: {name}", 404)
            return self._meta(row, db.execute("SELECT count(*) FROM data WHERE tbl = ?", (row["name"],)).fetchone()[0])

    def _save_meta(self, db, meta: dict) -> None:
        db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (meta["name"], meta["label"], meta["description"], json.dumps(meta["columns"], ensure_ascii=False),
                    json.dumps(meta["policy"], ensure_ascii=False), meta.get("source") or "console",
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

    def _clean_columns(self, columns: list[dict]) -> list[dict]:
        if not columns:
            raise TableError("컬럼이 하나 이상 있어야 합니다")
        if len(columns) > MAX_COLUMNS:
            raise TableError(f"컬럼이 너무 많습니다 ({MAX_COLUMNS}개까지)")
        clean = []
        for c in columns:
            name = check_name(c.get("name"), "컬럼")
            if name.lower() in (x["name"].lower() for x in clean):
                raise TableError(f"컬럼 이름이 겹칩니다: {name}")
            if c.get("type", "text") not in TYPES:
                raise TableError(f"컬럼 '{name}' 의 형식은 text 또는 number")
            clean.append({"name": name, "type": c.get("type", "text"), "description": str(c.get("description") or "").strip()})
        return clean

    def create(self, name: str, columns: list[dict], label: str | None = None, description: str | None = None,
               source: str = "console") -> dict:
        name = check_name(name)
        columns = self._clean_columns(columns)
        with _lock, self._db() as db:
            if db.execute("SELECT 1 FROM meta WHERE name = ?", (name,)).fetchone():
                raise TableError(f"이미 있는 테이블: {name}", 409)
            self._save_meta(db, {"name": name, "label": (label or "").strip() or name, "description": (description or "").strip(),
                                 "columns": columns, "policy": clean_policy(None, columns), "source": source})
        return self.get(name)

    def update(self, name: str, label: str | None = None, description: str | None = None,
               columns: list[dict] | None = None, policy: dict | None = None) -> dict:
        """이름표·설명·컬럼 설명·권한을 바꾼다 (컬럼 추가·삭제는 add_column·drop_column)."""
        with _lock, self._db() as db:
            meta = self.get(name)
            if label is not None:
                meta["label"] = label.strip() or meta["name"]
            if description is not None:
                meta["description"] = description.strip()
            for c in columns or []:
                target = next((x for x in meta["columns"] if x["name"] == c.get("name")), None)
                if target is None:
                    raise TableError(f"없는 컬럼: {c.get('name')}", 404)
                if "description" in c:
                    target["description"] = str(c["description"] or "").strip()
            if policy is not None:
                meta["policy"] = clean_policy(policy, meta["columns"])
            self._save_meta(db, meta)
        return self.get(name)

    def delete(self, name: str) -> None:
        meta = self.get(name)
        with _lock, self._db() as db:
            db.execute("DELETE FROM data WHERE tbl = ?", (meta["name"],))
            db.execute("DELETE FROM meta WHERE name = ?", (meta["name"],))

    def add_column(self, name: str, column: dict) -> dict:
        with _lock, self._db() as db:
            meta = self.get(name)
            meta["columns"] = self._clean_columns([*meta["columns"], column])
            self._save_meta(db, meta)
        return self.get(name)

    def drop_column(self, name: str, column: str) -> dict:
        with _lock, self._db() as db:
            meta = self.get(name)
            kept = [c for c in meta["columns"] if c["name"] != column]
            if len(kept) == len(meta["columns"]):
                raise TableError(f"없는 컬럼: {column}", 404)
            if not kept:
                raise TableError("마지막 컬럼은 지울 수 없습니다 (테이블을 지우세요)")
            meta["columns"] = kept
            policy = meta["policy"]
            if policy["row_filter"]["column"] == column:
                policy["row_filter"] = {"mode": "none", "column": None}  # 기준 컬럼이 없어지면 행 필터도 풀린다 (화면에 안내)
            meta["policy"] = clean_policy(policy, kept)
            self._save_meta(db, meta)
        return self.get(name)

    # ----- 행 -----

    def _clean_row(self, meta: dict, row: dict, where: str = "") -> dict:
        if not isinstance(row, dict):
            raise TableError("행은 {컬럼: 값} 형식이어야 합니다")
        return {c["name"]: to_value(row.get(c["name"]), c, where) for c in meta["columns"]}

    def rows(self, name: str, offset: int = 0, limit: int = 50, q: str | None = None) -> dict:
        """원본 행 (권한 적용 전, 화면용). q 는 아무 컬럼에나 들어 있는 글자."""
        meta = self.get(name)
        names = [c["name"] for c in meta["columns"]]
        with self._db() as db:
            if q:  # 값에서만 찾아야 하므로(컬럼 이름 제외) 읽어서 거른다. MOCK 규모(테이블당 5만 행)라 충분하다
                needle = q.lower()
                every = [(r["rid"], json.loads(r["body"])) for r in db.execute(
                    "SELECT rid, body FROM data WHERE tbl = ? ORDER BY rid", (meta["name"],))]
                found = [(rid, body) for rid, body in every
                         if any(needle in str(body.get(k)).lower() for k in names if body.get(k) is not None)]
                total, found = len(found), found[offset: offset + limit]
            else:
                total = meta["row_count"]
                found = [(r["rid"], json.loads(r["body"])) for r in db.execute(
                    "SELECT rid, body FROM data WHERE tbl = ? ORDER BY rid LIMIT ? OFFSET ?", (meta["name"], limit, offset))]
        return {"total": total, "offset": offset, "rows": [{"_rid": rid, **{k: body.get(k) for k in names}} for rid, body in found]}

    def all_rows(self, name: str) -> list[dict]:
        with self._db() as db:
            return [json.loads(r["body"]) for r in db.execute("SELECT body FROM data WHERE tbl = ? ORDER BY rid", (name,))]

    def add_row(self, name: str, row: dict) -> dict:
        meta = self.get(name)
        if meta["row_count"] >= MAX_ROWS:
            raise TableError(f"행이 너무 많습니다 ({MAX_ROWS:,}행까지)")
        clean = self._clean_row(meta, row)
        with _lock, self._db() as db:
            rid = db.execute("INSERT INTO data (tbl, body) VALUES (?, ?)",
                             (meta["name"], json.dumps(clean, ensure_ascii=False))).lastrowid
        return {"_rid": rid, **clean}

    def update_row(self, name: str, rid: int, row: dict) -> dict:
        meta = self.get(name)
        with _lock, self._db() as db:
            found = db.execute("SELECT body FROM data WHERE rid = ? AND tbl = ?", (rid, meta["name"])).fetchone()
            if found is None:
                raise TableError(f"없는 행: {rid}", 404)
            clean = self._clean_row(meta, {**json.loads(found["body"]), **row})
            db.execute("UPDATE data SET body = ? WHERE rid = ?", (json.dumps(clean, ensure_ascii=False), rid))
        return {"_rid": rid, **clean}

    def delete_row(self, name: str, rid: int) -> None:
        meta = self.get(name)
        with _lock, self._db() as db:
            if db.execute("DELETE FROM data WHERE rid = ? AND tbl = ?", (rid, meta["name"])).rowcount != 1:
                raise TableError(f"없는 행: {rid}", 404)

    # ----- CSV -----

    def import_csv(self, name: str, data: bytes, mode: str, label: str | None = None, description: str | None = None,
                   source: str = "csv") -> dict:
        """mode: create(새 테이블) | replace(전체 교체: 컬럼도 CSV 대로, 없으면 새로 만듦) | append(행 추가: 컬럼은 그대로)."""
        if mode not in ("create", "replace", "append"):
            raise TableError("mode 는 create, replace, append 중 하나")
        name = check_name(name)
        header, body = parse_csv(data)
        names, renamed = normalize_headers(header)
        existing = self.get(name, missing_ok=True)
        if mode == "create" and existing:
            raise TableError(f"이미 있는 테이블: {name} (전체 교체 또는 행 추가를 고르세요)", 409)
        if mode == "append" and not existing:
            raise TableError(f"없는 테이블: {name} (행 추가는 있는 테이블에만 할 수 있습니다)", 404)

        dropped: list[str] = []
        if mode == "append":
            known = {c["name"].lower(): c for c in existing["columns"]}
            unknown = [n for n in names if n.lower() not in known]
            if unknown:
                raise TableError(f"테이블에 없는 컬럼: {', '.join(unknown)} (컬럼을 바꾸려면 전체 교체를 쓰세요)")
            if existing["row_count"] + len(body) > MAX_ROWS:
                raise TableError(f"행이 너무 많습니다 (합쳐서 {MAX_ROWS:,}행까지)")
            columns = existing["columns"]
            picked = [known[n.lower()] for n in names]
        else:
            columns = infer_columns(names, body)
            if existing:  # 같은 이름의 컬럼은 설명을 물려받는다
                old = {c["name"]: c for c in existing["columns"]}
                for c in columns:
                    c["description"] = old.get(c["name"], {}).get("description", "")
                dropped = [n for n in old if n not in {c["name"] for c in columns}]
            picked = columns
        rows = [json.dumps({**({c["name"]: None for c in columns} if mode == "append" else {}),
                            **{col["name"]: to_value(value, col, f"{i}번째 줄: ") for col, value in zip(picked, r)}},
                           ensure_ascii=False) for i, r in enumerate(body, 2)]

        name = existing["name"] if existing else name  # 행은 항상 테이블의 원래 이름(대소문자 포함)으로 저장한다
        with _lock, self._db() as db:
            if mode != "append":
                policy = dict(existing["policy"]) if existing else None
                if policy and policy["row_filter"]["column"] not in {c["name"] for c in columns}:
                    policy["row_filter"] = {"mode": "none", "column": None}
                self._save_meta(db, {"name": name, "label": (label or "").strip() or (existing["label"] if existing else name),
                                     "description": (description if description is not None else
                                                     (existing["description"] if existing else "")).strip(),
                                     "columns": columns, "policy": clean_policy(policy, columns), "source": source})
                db.execute("DELETE FROM data WHERE tbl = ?", (name,))
            db.executemany("INSERT INTO data (tbl, body) VALUES (?, ?)", [(name, r) for r in rows])
        meta = self.get(name)
        return {"table": meta, "mode": mode, "created": existing is None, "rows_imported": len(rows),
                "renamed_columns": renamed, "dropped_columns": dropped}

    def export_csv(self, name: str) -> bytes:
        meta = self.get(name)
        names = [c["name"] for c in meta["columns"]]
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(names)
        for row in self.all_rows(meta["name"]):
            writer.writerow(["" if row.get(n) is None else row.get(n) for n in names])
        return out.getvalue().encode("utf-8-sig")  # BOM: 엑셀에서 한글이 깨지지 않게

    # ----- 요청자 기준 조회 -----

    def visible(self, username: str, info: dict) -> list[dict]:
        """이 사용자가 조회할 수 있는 테이블과 보이는 컬럼·제한."""
        result = []
        for meta in self.catalog():
            view = view_for(meta, username, info)
            if view is None:
                continue
            result.append({"table": meta["name"], "label": meta["label"], "description": meta["description"],
                           "columns": [{"name": c["name"], "type": c["type"], "description": c["description"],
                                        **({"masked": True} if c["name"] in view["masked"] else {})}
                                       for c in meta["columns"] if c["name"] not in view["hidden"]],
                           "restrictions": describe_view(view)})
        return result

    def describe(self, name: str, username: str, info: dict, samples: int = 3) -> dict:
        meta = self.get(name)
        view = view_for(meta, username, info)
        if view is None:
            raise QueryDenied("TBL-1 테이블 권한", f"테이블 {meta['name']} 을(를) 조회할 권한이 없습니다")
        rows = [apply_view(r, meta["columns"], view) for r in self.all_rows(meta["name"]) if row_visible(r, view, username, info)]
        entry = next(t for t in self.visible(username, info) if t["table"] == meta["name"])
        return {**entry, "visible_rows": len(rows), "sample_rows": rows[:samples]}

    def query(self, sql: str, username: str, info: dict, max_rows: int = 100) -> dict:
        """읽기 전용 SELECT 1문장을 요청자 권한 범위의 데이터 위에서 실행한다."""
        sql = (sql or "").strip().rstrip(";").strip()
        if not sql:
            raise TableError("sql 이 비어 있습니다")
        if len(sql) > MAX_SQL_CHARS:
            raise TableError(f"SQL 이 너무 깁니다 ({MAX_SQL_CHARS:,}자까지)")
        if not re.match(r"(?is)^\s*(select|with)\b", sql):
            raise QueryDenied("SQL-1 읽기 전용", "SELECT 만 실행할 수 있습니다 (INSERT·UPDATE·DELETE·DDL 불가)")
        max_rows = max(1, min(int(max_rows or 100), MAX_RESULT_ROWS))

        # SQL 에 이름이 나온 테이블만 싣는다. 권한이 없는 테이블은 싣지 않고, SQL 이 실제로 그 테이블을 읽으려 할 때 거부한다
        # (다른 테이블의 컬럼 이름이 우연히 같은 경우까지 거부하지 않도록)
        used, denied = [], set()
        for meta in self.catalog():
            if _mentions(sql, meta["name"]):
                view = view_for(meta, username, info)
                if view:
                    used.append((meta, view))
                else:
                    denied.add(meta["name"].lower())

        mem = sqlite3.connect(":memory:")
        try:
            hidden: set[str] = set()
            for meta, view in used:
                cols = [c for c in meta["columns"] if c["name"] not in view["hidden"]]
                hidden |= {h.lower() for h in view["hidden"]}
                mem.execute(f"CREATE TABLE {_quote(meta['name'])} ("
                            + ", ".join(f"{_quote(c['name'])} {'NUMERIC' if c['type'] == 'number' else 'TEXT'}" for c in cols) + ")")
                visible = [apply_view(r, meta["columns"], view) for r in self.all_rows(meta["name"])
                           if row_visible(r, view, username, info)]
                mem.executemany(f"INSERT INTO {_quote(meta['name'])} VALUES ({', '.join('?' * len(cols))})",
                                [[r[c["name"]] for c in cols] for r in visible])
            mem.commit()

            allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
            mem.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
            deadline = time.monotonic() + QUERY_SECONDS
            mem.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
            try:
                cursor = mem.execute(sql)
                fetched = cursor.fetchmany(max_rows + 1)
            except (sqlite3.Error, sqlite3.Warning) as e:
                message = str(e)
                if "one statement" in message:  # 여러 문장 (파이썬 버전에 따라 Warning 또는 ProgrammingError)
                    raise QueryDenied("SQL-1 읽기 전용", "SELECT 1문장만 실행할 수 있습니다")
                if "not authorized" in message or "prohibited" in message:
                    raise QueryDenied("SQL-1 읽기 전용", "SELECT 만 실행할 수 있습니다 (INSERT·UPDATE·DELETE·DDL 불가)")
                if "interrupted" in message:
                    raise TableError(f"조회가 {QUERY_SECONDS:.0f}초를 넘어 중단했습니다. 조건을 좁히세요", 400)
                no_table = re.search(r"no such table: (?:\w+\.)?\"?(\w+)\"?", message)
                if no_table and no_table.group(1).lower() in denied:
                    raise QueryDenied("TBL-1 테이블 권한", f"테이블 {no_table.group(1)} 을(를) 조회할 권한이 없습니다")
                no_column = re.search(r"no such column: (?:\w+\.)?\"?(\w+)\"?", message)
                if no_column and no_column.group(1).lower() in hidden:
                    message += " (이 사용자에게는 권한이 없어 숨겨진 컬럼입니다)"
                elif no_table:
                    message += " (list_tables 로 테이블 이름을 확인하세요)"
                raise TableError(f"SQL 오류: {message}", 400)
            columns = [d[0] for d in cursor.description or []]
        finally:
            mem.close()

        def cell(v):
            if isinstance(v, bytes):
                v = v.decode("utf-8", errors="replace")
            return v[:MAX_CELL_CHARS] if isinstance(v, str) else v

        return {"columns": columns, "rows": [dict(zip(columns, map(cell, r))) for r in fetched[:max_rows]],
                "row_count": min(len(fetched), max_rows), "truncated": len(fetched) > max_rows,
                "tables": [{"table": m["name"], "restrictions": describe_view(v)} for m, v in used]}
