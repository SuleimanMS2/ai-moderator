"""WebSocket: рассылка новых сообщений и решений всем, кто открыл панель эфира."""

from collections import defaultdict

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        # stream_id -> открытые соединения панели этого эфира
        self.connections: dict[int, set[WebSocket]] = defaultdict(set)

    async def connect(self, stream_id: int, ws: WebSocket) -> None:
        """Соединение уже принято (ws.accept), добавляем его в рассылку."""
        self.connections[stream_id].add(ws)

    def disconnect(self, stream_id: int, ws: WebSocket) -> None:
        self.connections[stream_id].discard(ws)

    async def broadcast(self, stream_id: int, event: dict) -> None:
        dead = []
        for ws in list(self.connections[stream_id]):
            try:
                await ws.send_json(event)
            except Exception:  # вкладку закрыли, соединение оборвалось
                dead.append(ws)
        for ws in dead:
            self.disconnect(stream_id, ws)

    def count(self) -> int:
        return sum(len(s) for s in self.connections.values())


manager = ConnectionManager()
