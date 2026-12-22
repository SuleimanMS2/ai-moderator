"""Имитация Zoom: отправляет на сервер сообщение чата так же, как это делает Zoom.

Нужен, чтобы проверить подключение без настоящей Zoom-встречи.
Адрес и Secret Token те же, что на странице /zoom.html.

Пример:
    python scripts/zoom_simulate.py --url http://localhost:8000/api/integrations/zoom/webhook/КЛЮЧ --secret my-secret --text "ты дурак"
"""

import argparse
import hashlib
import hmac
import json
import time
import urllib.request
import uuid


def main() -> None:
    parser = argparse.ArgumentParser(description="Отправить сообщение чата как Zoom")
    parser.add_argument("--url", required=True, help="ваш адрес вебхука со страницы /zoom.html")
    parser.add_argument("--secret", required=True, help="Secret Token, который вы ввели на странице /zoom.html")
    parser.add_argument("--text", required=True, help="текст сообщения")
    parser.add_argument("--name", default="Участник Zoom", help="имя отправителя")
    parser.add_argument("--meeting-id", type=int, default=85746352411, help="ID встречи")
    args = parser.parse_args()

    event = {
        "event": "meeting.chat_message_sent",
        "event_ts": int(time.time() * 1000),
        "payload": {
            "account_id": "simulator",
            "object": {
                "id": args.meeting_id,
                "uuid": "simulator",
                "chat_message": {
                    "date_time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "sender_name": args.name,
                    "sender_session_id": "simulator",
                    "sender_type": "guest",
                    "message_id": str(uuid.uuid4()),
                    "message_content": args.text,
                },
            },
        },
    }
    body = json.dumps(event, ensure_ascii=False).encode()
    timestamp = str(int(time.time()))
    signature = "v0=" + hmac.new(args.secret.encode(), f"v0:{timestamp}:".encode() + body, hashlib.sha256).hexdigest()

    request = urllib.request.Request(
        args.url,
        data=body,
        headers={"Content-Type": "application/json", "x-zm-signature": signature, "x-zm-request-timestamp": timestamp},
    )
    with urllib.request.urlopen(request) as response:
        print(response.status, response.read().decode())


if __name__ == "__main__":
    main()
