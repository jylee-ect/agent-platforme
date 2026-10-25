"""입력 가드레일: 개인정보를 GPT 로 보내거나 DB 에 저장하기 전에 마스킹한다."""
import re

# 숫자 경계는 \b 대신 lookaround 로 판단한다 (한글과 붙어 있어도 잡기 위해)
PII_PATTERNS: list[tuple[str, re.Pattern]] = [
    # 앞 6자리가 생년월일(YYMMDD) 형태일 때만 (13자리 주문번호 등 오탐 방지)
    ("주민등록번호", re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[- ]?[1-8]\d{6}(?!\d)")),
    ("카드번호", re.compile(r"(?<!\d)(?:\d{4}[- ]?){3}\d{4}(?!\d)")),
    ("휴대폰번호", re.compile(r"(?<!\d)01[016789][- ]?\d{3,4}[- ]?\d{4}(?!\d)")),
]


def mask_pii(text: str) -> tuple[str, dict[str, int]]:
    """마스킹된 문자열과 {종류: 건수} 를 반환한다."""
    found: dict[str, int] = {}
    for label, pattern in PII_PATTERNS:
        text, n = pattern.subn(f"[{label}]", text)
        if n:
            found[label] = n
    return text, found
