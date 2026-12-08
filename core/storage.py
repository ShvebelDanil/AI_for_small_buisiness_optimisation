"""Порт хранилища. Ядро не знает, SQLite за ним или PostgreSQL."""
from typing import Protocol


class Storage(Protocol):
    def load_session(self, session_id: str) -> dict | None:
        """Состояние диалога или None, если диалог новый."""
        ...

    def save_session(self, session_id: str, state: dict) -> None: ...

    def add_record(self, kind: str, data: dict) -> int:
        """Сохраняет запись на диагностику ("booking"), жалобу ("complaint"), вопрос для человека ("handoff"),
        отказ в записи ("refusal") или ответ о статусе заказа ("status_request"), возвращает номер."""
        ...

    def get_records(self, kind: str) -> list[dict]:
        """Все записи одного вида, каждая со своим "id"."""
        ...

    def get_record(self, record_id: int) -> dict | None:
        """Запись или жалоба по номеру: ее поля плюс "id"."""
        ...

    def update_record(self, record_id: int, changes: dict) -> None:
        """Дописывает или меняет поля записи, например {"status": "cancelled"}."""
        ...

    def get_order(self, order_id: int) -> dict | None:
        """Заказ в ремонте: {"id", "device", "status"} или None."""
        ...
