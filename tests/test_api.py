from tests.conftest import ADMIN


def post(client, stream_id, text, author="Гость", **headers):
    return client.post("/api/messages", json={"stream_id": stream_id, "author": author, "text": text}, headers=headers)


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_demo_stream_is_seeded(client):
    streams = client.get("/api/streams").json()
    assert len(streams) == 1
    assert streams[0]["topic"]


def test_create_stream(client):
    r = client.post("/api/streams", json={"title": "Новый эфир", "topic": "Python"})
    assert r.status_code == 201
    assert len(client.get("/api/streams").json()) == 2


def test_message_is_checked_and_saved(client, stream_id):
    r = post(client, stream_id, "Пиши в лс, заработок 300$")
    assert r.status_code == 201
    body = r.json()
    assert body["decision"] == "hide"
    assert body["category"] == "spam"
    assert body["checked_by"] == "rules"
    assert body["visible"] is False
    assert body["created_at"].endswith("+00:00")

    history = client.get(f"/api/streams/{stream_id}/messages").json()
    assert history[0]["id"] == body["id"]


def test_validation(client, stream_id):
    assert post(client, stream_id, "").status_code == 422
    assert post(client, 9999, "привет").status_code == 404


def test_filter_by_decision(client, stream_id):
    post(client, stream_id, "Всем привет")
    post(client, stream_id, "Вы идиоты")
    hidden = client.get(f"/api/streams/{stream_id}/messages?decision=hide").json()
    assert [m["text"] for m in hidden] == ["Вы идиоты"]


def test_moderator_review(client, stream_id):
    msg = post(client, stream_id, "Я тебя найду и убью").json()
    assert msg["decision"] == "escalate"
    assert msg["visible"] is False

    r = client.post(f"/api/messages/{msg['id']}/review", json={"action": "reject"})
    assert r.json()["review"] == "rejected"

    r = client.post(f"/api/messages/{msg['id']}/review", json={"action": "approve"})
    assert r.json()["visible"] is True
    assert client.post("/api/messages/9999/review", json={"action": "approve"}).status_code == 404


def test_stream_stats(client, stream_id):
    post(client, stream_id, "Всем привет")
    post(client, stream_id, "Вы идиоты")
    post(client, stream_id, "убью всех")
    stats = client.get(f"/api/streams/{stream_id}/stats").json()
    assert stats["total"] == 3
    assert stats["allowed"] == 1
    assert stats["hidden"] == 1
    assert stats["pending"] == 1
    assert stats["by_category"]["insult"] == 1


def test_websocket_receives_new_messages(client, stream_id):
    with client.websocket_connect(f"/api/ws/streams/{stream_id}") as ws:
        msg = post(client, stream_id, "Привет из теста").json()
        event = ws.receive_json()
        assert event["type"] == "message"
        assert event["data"]["id"] == msg["id"]

        client.post(f"/api/messages/{msg['id']}/review", json={"action": "reject"})
        event = ws.receive_json()
        assert event["type"] == "review"
        assert event["data"]["review"] == "rejected"


def test_admin_requires_token(client):
    assert client.get("/api/admin/overview").status_code == 401
    assert client.get("/api/admin/overview", headers={"X-Admin-Token": "wrong"}).status_code == 401


def test_admin_overview_counts_users_and_words(client, stream_id):
    post(client, stream_id, "Ты дурак", **{"X-Client-Id": "browser-1"})
    post(client, stream_id, "Сам дурак", **{"X-Client-Id": "browser-2"})
    post(client, stream_id, "Всем привет", **{"X-Client-Id": "browser-1"})

    data = client.get("/api/admin/overview", headers=ADMIN).json()
    assert data["users"]["panel"] == 2
    assert data["users"]["api"] == 1  # фикстура stream_id ходила в API без X-Client-Id
    assert data["messages"]["total"] == 3
    assert data["messages"]["hidden"] == 2
    assert data["top_words"][0] == {"word": "дурак", "count": 2}
    assert sum(data["hourly"]) == 3


def test_admin_manages_words(client, stream_id):
    r = client.post("/api/admin/words", json={"word": "Кирпич", "category": "spam"}, headers=ADMIN)
    assert r.status_code == 201
    assert client.post("/api/admin/words", json={"word": "кирпич", "category": "spam"}, headers=ADMIN).status_code == 409

    # новое слово сразу работает в проверке
    assert post(client, stream_id, "продаю кирпичи").json()["decision"] == "hide"

    client.delete(f"/api/admin/words/{r.json()['id']}", headers=ADMIN)
    assert post(client, stream_id, "продаю кирпичи").json()["decision"] == "allow"


def test_admin_sees_who_tried_what(client, stream_id):
    panel = {"X-Client-Id": "browser-1", "User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/130"}
    client.post("/api/messages", json={"stream_id": stream_id, "author": "А", "text": "Привет", "source": "demo"}, headers=panel)
    msg = client.post(
        "/api/messages", json={"stream_id": stream_id, "author": "А", "text": "Вы идиоты", "source": "panel"}, headers=panel
    ).json()
    client.post(f"/api/messages/{msg['id']}/review", json={"action": "approve"}, headers=panel)
    client.post("/api/streams", json={"title": "Мой эфир"}, headers=panel)
    post(client, stream_id, "Сообщение через API")  # без X-Client-Id

    visitors = {v["id"]: v for v in client.get("/api/admin/visitors", headers=ADMIN).json()}
    me = visitors["browser-1"]
    assert me["kind"] == "panel"
    assert "Chrome" in me["user_agent"]
    assert (me["demo"], me["manual"], me["api"]) == (1, 1, 0)
    assert me["reviews"] == 1
    assert me["streams_created"] == 1

    api_user = next(v for v in visitors.values() if v["kind"] == "api")
    assert api_user["id"].startswith("api-")
    assert api_user["api"] == 1

    detail = client.get("/api/admin/visitors/browser-1", headers=ADMIN).json()
    assert [m["text"] for m in detail["messages"]] == ["Вы идиоты", "Привет"]
    assert detail["reviews"][0]["review"] == "approved"
    assert client.get("/api/admin/visitors/nobody", headers=ADMIN).status_code == 404


def test_pages_are_served(client):
    assert "AI-модератор" in client.get("/").text
    r = client.get("/admin", follow_redirects=False)
    assert r.headers["location"] == "/admin.html"
    assert "Админ-панель" in client.get("/admin").text
