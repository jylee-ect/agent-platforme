r"""MOCK 외부 시스템: 웹훅으로 이벤트를 보낸다 (관제·ITSM 등에서 알람이 발생한 상황 재현).

    .\.venv\Scripts\python.exe mock_systems\send_event.py --hook 3 --token wh_xxx --scenario door_alarm --wait

  --hook      웹훅 번호 (화면 '웹훅' 또는 POST /webhooks 응답의 id)
  --token     웹훅 토큰 (만들 때 한 번만 표시됨)
  --scenario  door_alarm | ticket_created | vip_complaint | custom
  --data      custom 일 때 보낼 JSON 문자열
  --wait      실행 결과까지 기다림 (없으면 접수(202)만 확인)
"""
import argparse
import json
import os
import sys
from datetime import datetime

import requests

SCENARIOS = {
    "door_alarm": {"source": "access-control", "event": "door_forced_open", "site_id": "S-GN01", "door": "D3",
                   "severity": "high", "message": "강남 사옥 D3 출입문 강제 개방 감지"},
    "ticket_created": {"source": "itsm", "event": "ticket_created", "ticket_id": "INC-1003", "priority": "P2",
                       "message": "판교 사이트 CCTV 3번 영상 끊김 티켓 접수"},
    "vip_complaint": {"source": "crm", "event": "vip_complaint", "customer_id": "C-001", "channel": "콜센터",
                      "message": "VIP 고객 출동 지연 민원 접수. 고객 정보와 최근 VOC 확인 필요"},
}

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--backend", default=os.getenv("BACKEND_URL", "http://127.0.0.1:8000"))
parser.add_argument("--hook", type=int, required=True)
parser.add_argument("--token", required=True)
parser.add_argument("--scenario", default="door_alarm", choices=[*SCENARIOS, "custom"])
parser.add_argument("--data", help="custom 시나리오의 JSON")
parser.add_argument("--wait", action="store_true")
args = parser.parse_args()

payload = json.loads(args.data) if args.scenario == "custom" else {**SCENARIOS[args.scenario],
                                                                   "occurred_at": datetime.now().isoformat(timespec="seconds")}
resp = requests.post(f"{args.backend.rstrip('/')}/hooks/{args.hook}", params={"wait": args.wait},
                     headers={"X-Webhook-Token": args.token}, json=payload, timeout=600)
print(f"HTTP {resp.status_code}")
try:
    print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
except ValueError:
    print(resp.text)
sys.exit(0 if resp.ok else 1)
