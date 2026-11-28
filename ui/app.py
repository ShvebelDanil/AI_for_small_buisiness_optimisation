"""Демо-сайт сервиса: главная страница и чат с ботом. Запуск из корня проекта:  streamlit run ui/app.py

Все тексты и цены на главной берутся из конфига бизнеса, из него же бот берет справку.
Поэтому сайт и бот не могут назвать клиенту разные цены или часы работы.
Оформление главной лежит в ui/landing.css, покадровая прокрутка в ui/landing.js, фотографии в ui/static."""
import sys
import time
import uuid
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))  # streamlit запускает файл не из корня проекта

import streamlit as st

from core.orchestrator import Orchestrator
from core.profile import load_profile
from providers import make_provider
from storage.sqlite import SQLiteStorage

DAYS = {"пн": "Понедельник", "вт": "Вторник", "ср": "Среда", "чт": "Четверг", "пт": "Пятница", "сб": "Суббота", "вс": "Воскресенье"}


@st.cache_resource
def get_bot():
    profile = load_profile("businesses/repair_service.yaml")
    storage = SQLiteStorage("data.db")
    # Демо-заказы, чтобы было о чем спросить статус
    storage.add_order(1542, "ноутбук Asus", "в ремонте")
    storage.add_order(87, "кофемашина DeLonghi", "готов к выдаче")
    return Orchestrator(make_provider(profile["llm"]), storage, profile), profile


bot, profile = get_bot()


def rows(items: dict, empty: str = "") -> str:
    """Строки прейскуранта и расписания: название, точки, значение."""
    return "".join(
        f'<div class="row"><span>{escape(str(name))}</span><i></i>'
        + (f"<b>{escape(str(value))}</b>" if value else f'<b class="off">{empty}</b>') + "</div>"
        for name, value in items.items())


def home():
    prices = {name.capitalize(): f"{price} ₽" for name, price in profile["services"].items()}
    hours = {DAYS.get(day, day): value for day, value in profile["hours"].items()}
    conditions = "".join(f"<p>{escape(line)}</p>" for line in profile["info"].strip().splitlines())
    st.html(Path(__file__).with_name("landing.css"))
    # Скрипт покадровой прокрутки. Файл наш собственный, данных от пользователя в нем нет.
    st.html(f"<script>{Path(__file__).with_name('landing.js').read_text(encoding='utf-8')}</script>",
            unsafe_allow_javascript=True)
    st.html(f"""
<div class="lp">
  <section class="hero">
    <nav><a href="#about" target="_self">О мастерской</a><a href="#prices" target="_self">Цены</a><a href="chat" target="_self">Чат</a></nav>
    <div class="eyebrow">{escape(profile["name"])}</div>
    <h1>{escape(profile["title"])}</h1>
    <p class="lead">Чиним то, что другие советуют выбросить. Аккуратно, с гарантией и без сюрпризов в чеке.</p>
    <div class="scroll">Листайте</div>
  </section>

  <section class="about" id="about">
    <div class="eyebrow">О мастерской</div>
    <h2>Сначала диагностика, потом решение</h2>
    <p class="lead">{escape(profile["about"])}</p>
    <div class="cards" id="prices">
      <div class="card"><h3>Диагностика</h3>{rows(prices)}</div>
      <div class="card"><h3>Часы работы</h3>{rows(hours, "выходной")}</div>
      <div class="card"><h3>Условия и контакты</h3>{conditions}
        <p><b>Адрес:</b> {escape(profile["address"])}<br><b>Телефон:</b> {escape(profile["phone"])}</p></div>
    </div>
  </section>

  <section class="cta">
    <div class="eyebrow">Запись без звонков и ожидания</div>
    <h2>Администратор, который<br>отвечает за две секунды</h2>
    <p class="lead">В нашем чате работает ИИ-администратор. Опишите поломку своими словами: он подскажет вероятную причину,
      назовет цену диагностики и запишет вас на удобное время. Ночью, в выходной, в праздник.</p>
    <div class="stats">
      <div><strong>2 с</strong>среднее время ответа</div>
      <div><strong>24/7</strong>на связи без перерывов и очередей</div>
      <div><strong>0</strong>сообщений уходит на чужие серверы: модель работает на нашем компьютере</div>
    </div>
    <a class="button" href="chat" target="_self">Записаться</a>
    <div class="note">Откроется чат. Записаться, перенести или отменить визит можно одним сообщением.</div>
  </section>

  <footer>Демонстрационный сайт учебного проекта. Мастерская, адрес и телефон вымышлены.<br>
    Фото: Snapmaker 3D Printer, Blaz Erzetic, Revendo / <a href="https://unsplash.com" target="_blank">Unsplash</a></footer>
</div>""")


CHAT_WIDTH = 780  # ширина колонки чата в пикселях


def show_message(role: str, text: str, number: int, animate: bool = False):
    """Сообщение клиента справа в "пузыре", ответ бота обычным текстом слева."""
    if role == "user":
        with st.container(key=f"msg-user-{number}", horizontal_alignment="right"):
            st.markdown(text, width="content")
        return
    with st.container(key=f"msg-bot-{number}"):
        if animate:
            st.write_stream(typing(text))
        else:
            st.markdown(text)


def typing(text: str):
    """Выводит готовый ответ по словам, чтобы он не появлялся рывком."""
    for word in text.split(" "):
        yield word + " "
        time.sleep(0.025)


def chat():
    st.html(Path(__file__).with_name("chat.css"))
    session_id = st.session_state.setdefault("session_id", str(uuid.uuid4()))
    history = st.session_state.setdefault("chat", [])
    prompt = st.chat_input("Напишите сообщение", key="chat-input", width=CHAT_WIDTH, submit_mode="disable")

    # внешний контейнер только центрирует колонку чата под полем ввода
    with st.container(horizontal=True, horizontal_alignment="center"):
        with st.container(key="chat-col", width=CHAT_WIDTH):
            st.page_link(home_page, label="На главную", icon=":material/arrow_back:")

            if not history:
                # Пустой чат: приветствие и кнопки-подсказки. Кнопка отправляет боту обычное сообщение,
                # как если бы клиент набрал его сам, поэтому для бота ничего не меняется.
                welcome = st.empty()
                with welcome.container(key="chat-welcome"):
                    st.title("Чем могу помочь?", anchor=False)
                    st.markdown(f"Я ИИ-администратор мастерской «{profile['title'].split('«')[-1].rstrip('»')}». Опишите поломку своими словами или выберите действие.")
                    with st.container(key="chat-actions", horizontal=True, horizontal_alignment="center"):
                        for number, action in enumerate(profile.get("quick_actions", [])):
                            if st.button(action["label"], key=f"quick-{number}"):
                                prompt = action["text"]
                    with st.container(key="chat-hint"):
                        st.markdown("Для проверки статуса есть демо-заказы 1542 и 87.")
                if prompt:
                    welcome.empty()

            for number, (role, text) in enumerate(history):
                show_message(role, text, number)

            if prompt:
                show_message("user", prompt, len(history))
                with st.spinner("Печатает..."):
                    reply = bot.handle(session_id, prompt)
                show_message("assistant", reply, len(history) + 1, animate=True)
                history += [("user", prompt), ("assistant", reply)]


st.set_page_config(page_title=profile["title"], page_icon="🔧", layout="wide")
home_page = st.Page(home, title="Главная", default=True)
chat_page = st.Page(chat, title="Чат", url_path="chat")
st.navigation([home_page, chat_page], position="hidden").run()
