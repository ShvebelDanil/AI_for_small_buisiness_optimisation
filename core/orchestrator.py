"""Оркестратор: единственная точка входа для Streamlit, Telegram и скриптов эксперимента.

Новое обращение идет в классификатор, тот выбирает агента. Пока агент не закончил
(например, собирает данные для записи), следующие сообщения клиента идут сразу к нему.
Состояние диалога лежит в хранилище, поэтому перезапуск программы диалог не обрывает."""
from datetime import datetime

from core.booking import booking_agent
from core.classifier import classify
from core.info import info_agent
from core.llm import LLMProvider
from core.slots import AVAILABILITY
from core.requests_agent import complaint_agent, my_booking_agent, status_agent
from core.storage import Storage

# Агент: функция (llm, storage, profile, state, text, now) -> (ответ, закончен ли диалог)
AGENTS = {"booking": booking_agent, "my_booking": my_booking_agent, "status": status_agent,
          "complaint": complaint_agent, "other": info_agent}
KEEP_AFTER_DIALOG = ("bookings",)  # что помним о клиенте между диалогами
RECENT_LINES = 4  # столько последних реплик из общих вопросов передаем агенту записи как контекст


class Orchestrator:
    def __init__(self, llm: LLMProvider, storage: Storage, profile: dict, clock=datetime.now):
        unknown = set(profile["intents"]) - set(AGENTS)
        if unknown:
            raise ValueError(f"В конфиге есть типы обращений без агента: {unknown}")
        self.llm, self.storage, self.profile, self.clock = llm, storage, profile, clock
        self.last_intent = None  # последний ответ классификатора как есть (None, если не разобрали): для журнала и эксперимента

    def handle(self, session_id: str, text: str) -> str:
        state = self.storage.load_session(session_id)
        greeting = "" if state else self.profile["messages"]["greeting"] + " "  # здороваемся один раз с каждым клиентом
        state = state or {}
        if "agent" not in state:
            # непонятный ответ классификатора не тупик: отвечаем как на общий вопрос
            self.last_intent = classify(self.llm, self.profile, text, has_booking=bool(state.get("bookings")))
            state["agent"] = self.last_intent or "other"
        # ponytail: клиент не может сменить тему посреди записи (только отменить ее);
        # если это будет мешать, переклассифицировать каждое сообщение
        agent = state["agent"]
        reply, done = AGENTS[agent](self.llm, self.storage, self.profile, state, text, self.clock())
        if done:
            kept = {key: state[key] for key in KEEP_AFTER_DIALOG if key in state}
            # После общего вопроса ("сколько стоит починить телефон?") клиент часто пишет "запишите меня":
            # агент записи должен знать, о чем шла речь. Реплики других диалогов не храним,
            # чтобы день и время старой записи не попали в новую.
            # перечень свободных дней в контекст не кладем: модель принимала названные в нем дни за выбор клиента
            if agent == "other" and not AVAILABILITY.search(text):
                kept["recent"] = (state.get("recent", []) + [f"Клиент: {text}", f"Администратор: {reply}"])[-RECENT_LINES:]
            state = {"greeted": True, **kept}
        self.storage.save_session(session_id, state)
        return greeting + reply
