"""도구 레지스트리.

새 도구는 @tool 데코레이터로 등록하면 플랫폼 전체(에이전트 설정 화면, 런타임)에서 바로 쓸 수 있다.

risk        : 위험 등급 라벨 (low / medium / high). 관리자가 권한을 정할 때 참고하는 정보
roles       : 기본 허용 역할 (None = 모든 역할)
departments : 기본 허용 부서 (None = 모든 부서)

roles·departments 는 '최초 기본값'이다. 실제 적용 권한은 DB(tool_policies)에 있고 관리자 화면에서 바꾼다.
권한은 에이전트 소유자가 아니라 '대화를 요청한 사용자' 기준으로 매 요청마다 판단한다.
"""
import json
from dataclasses import dataclass
from typing import Callable


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # JSON Schema
    func: Callable[..., object]
    risk: str = "low"
    roles: tuple[str, ...] | None = None
    departments: tuple[str, ...] | None = None

    def to_openai(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def run(self, arguments: dict) -> str:
        try:
            result = self.func(**arguments)
        except Exception as e:  # 도구 실패는 모델에게 알려서 스스로 복구하게 한다
            return f"ERROR: {type(e).__name__}: {e}"
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, parameters: dict, risk: str = "low",
         roles: tuple[str, ...] | None = None, departments: tuple[str, ...] | None = None):
    if risk not in ("low", "medium", "high"):
        raise ValueError(f"알 수 없는 위험 등급: {risk}")

    def decorator(func):
        REGISTRY[name] = Tool(name, description, parameters, func, risk, roles, departments)
        return func

    return decorator
