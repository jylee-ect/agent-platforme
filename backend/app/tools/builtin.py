import ast
import ipaddress
import operator
import re
import socket
from datetime import datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

from .registry import tool


@tool(
    name="get_current_time",
    description="현재 날짜와 시간을 반환한다.",
    parameters={
        "type": "object",
        "properties": {
            "timezone": {"type": "string", "description": "IANA 시간대 (예: Asia/Seoul)", "default": "Asia/Seoul"}
        },
    },
)
def get_current_time(timezone: str = "Asia/Seoul") -> str:
    return datetime.now(ZoneInfo(timezone)).strftime("%Y-%m-%d %H:%M:%S %Z (%A)")


_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError("지원하지 않는 수식입니다")


@tool(
    name="calculator",
    description="사칙연산, 거듭제곱(**), 나머지(%) 수식을 정확히 계산한다.",
    parameters={
        "type": "object",
        "properties": {"expression": {"type": "string", "description": "예: (1200 * 0.15) + 30"}},
        "required": ["expression"],
    },
)
def calculator(expression: str) -> str:
    return str(_eval(ast.parse(expression, mode="eval").body))


def check_public_url(url: str) -> None:
    """SSRF 방지: 호스트가 공인 IP 로만 해석될 때 통과시킨다 (사설·루프백·링크로컬·예약 대역 차단)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("http(s) URL만 허용됩니다")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    for info in socket.getaddrinfo(parsed.hostname, port, proto=socket.IPPROTO_TCP):
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError(f"내부망·예약 주소로의 요청은 차단됩니다: {parsed.hostname} ({ip})")


@tool(
    name="fetch_url",
    description="공개 웹 페이지를 가져와 본문 텍스트를 반환한다 (최대 8000자). 내부망 주소는 차단된다.",
    parameters={
        "type": "object",
        "properties": {"url": {"type": "string", "description": "http(s) URL"}},
        "required": ["url"],
    },
    risk="high",  # 외부 네트워크 접근 + 웹 내용이 프롬프트 인젝션 경로가 될 수 있음
    roles=("admin",),
)
def fetch_url(url: str) -> str:
    # 리다이렉트로 내부망에 우회 접근하지 못하도록 단계마다 직접 검사한다
    for _ in range(5):
        check_public_url(url)
        resp = httpx.get(url, timeout=15, follow_redirects=False, headers={"User-Agent": "agent-platform/0.1"})
        if not resp.is_redirect:
            break
        url = str(resp.next_request.url)
    else:
        raise ValueError("리다이렉트가 너무 많습니다")
    resp.raise_for_status()
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", resp.text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:8000]
