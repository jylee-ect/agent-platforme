"""요청자 신원 전달: 하위 시스템(데이터 플랫폼)이 '누가 요청했는지'를 위조 없이 알 수 있게 하는 서명 토큰.

플랫폼은 데이터 접근 권한을 판단하지 않는다. 대신 요청자 신원을 HMAC-SHA256 으로 서명한 JWT(HS256)로 보내고,
데이터 플랫폼이 서명을 검증한 뒤 자기 권한 정보로 허용·거부·필터링을 결정한다.
X-Forwarded-User 같은 일반 헤더는 누구나 꾸며 보낼 수 있으므로 권한 판단 근거로 쓰면 안 된다.
"""
import base64
import hashlib
import hmac
import json
import time

ISSUER = "agent-platform"
HEADER_NAME = "X-Platform-Identity"
TTL_SECONDS = 120  # 짧게: 토큰이 새어도 재사용할 수 있는 시간을 줄인다


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(claims: dict, secret: str, ttl: int = TTL_SECONDS) -> str:
    now = int(time.time())
    payload = {"iss": ISSUER, "iat": now, "exp": now + ttl, **claims}
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


def verify(token: str, secret: str, leeway: int = 30) -> dict:
    """검증에 실패하면 ValueError. (하위 시스템 쪽 검증 예시이자 테스트용)"""
    try:
        head, body, sig = token.split(".")
    except ValueError:
        raise ValueError("토큰 형식 오류")
    expected = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise ValueError("서명 불일치")
    claims = json.loads(_unb64(body))
    if claims.get("exp", 0) + leeway < time.time():
        raise ValueError("만료된 토큰")
    return claims
