"""NODDY MK1 local network connector stub.

미래 네트워크가 호출할 자리다. 서버에 접속하지 않는다.
라이브 AI API와 API 키는 없다.

로컬 인터페이스:
  get_status()
  submit_track(local_path, title=None, artist=None)
  list_market(query=None)
  request_deal(track_id, dealer_id=None)

실행:
  py -3 network_connector.py --status
  py -3 network_connector.py --market
  py -3 network_connector.py --submit .\\track.wav --title demo
  py -3 network_connector.py --deal local-track
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone


PROTOCOL = "noddy-network-stub/0.1"
MODE = "local-stub"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _base(**extra):
    payload = {
        "ok": True,
        "protocol": PROTOCOL,
        "mode": MODE,
        "server_contacted": False,
        "network": "not-built",
        "ts": _now(),
    }
    payload.update(extra)
    return payload


def get_status():
    """네트워크 자리 상태. 항상 로컬 스텁이다."""
    return _base(
        connected=False,
        message="네트워크는 아직 없다. 로컬 커넥터 자리만 있다.",
    )


def submit_track(local_path, title=None, artist=None):
    """작업물 제출 자리. 파일을 서버로 올리지 않는다."""
    path = os.path.abspath(local_path) if local_path else ""
    exists = bool(path) and os.path.isfile(path)
    return _base(
        accepted=False,
        queued_locally=exists,
        local_path=path,
        title=title,
        artist=artist,
        message=(
            "로컬 파일만 확인했다. 업로드 서버는 아직 없다."
            if exists
            else "로컬 파일이 없다. 서버에도 보내지 않았다."
        ),
    )


def list_market(query=None):
    """시장 목록 자리. 서버 목록을 가져오지 않는다."""
    return _base(
        query=query,
        items=[],
        message="시장 서버는 아직 없다. 빈 목록을 돌려준다.",
    )


def request_deal(track_id, dealer_id=None):
    """딜 요청 자리. 매칭 서버를 호출하지 않는다."""
    return _base(
        track_id=track_id,
        dealer_id=dealer_id,
        deal=None,
        message="딜 서버는 아직 없다. 요청을 로컬에서만 기록 형태로 돌려준다.",
    )


def main():
    ap = argparse.ArgumentParser(description="NODDY local network connector stub")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--market", action="store_true")
    ap.add_argument("--query", default=None)
    ap.add_argument("--submit", default=None, help="local audio path; not uploaded")
    ap.add_argument("--title", default=None)
    ap.add_argument("--artist", default=None)
    ap.add_argument("--deal", default=None, help="local track id")
    ap.add_argument("--dealer", default=None)
    args = ap.parse_args()

    if args.submit:
        result = submit_track(args.submit, title=args.title, artist=args.artist)
    elif args.deal:
        result = request_deal(args.deal, dealer_id=args.dealer)
    elif args.market:
        result = list_market(args.query)
    else:
        result = get_status()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
