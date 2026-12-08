"""Проверка оркестратора и агентов без модели. Запуск из корня: python -m tests.test_dialog"""
from datetime import datetime

from core.booking import explicit_time, find_phone, normalize_phone, parse_json
from core.dates import NoSuchDate, resolve_date, resolve_time
from core.slots import free_slots_text, free_times
from core.orchestrator import Orchestrator
from core.profile import load_profile
from storage.sqlite import SQLiteStorage


class ScriptedLLM:
    """Отдает заранее заданные ответы по очереди."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def chat(self, messages, temperature=0.0):
        self.last = messages
        return self.answers.pop(0)


profile = load_profile("businesses/repair_service.yaml")
NOW = datetime(2026, 11, 13, 12, 0)  # пятница


def make(*answers):
    storage = SQLiteStorage(":memory:")
    return Orchestrator(ScriptedLLM(*answers), storage, profile, clock=lambda: NOW), storage


assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
assert parse_json("не знаю") == {}

for words, expected in {
    "завтра": "2026-11-14", "на послезавтра": "2026-11-15", "сегодня вечером": "2026-11-13",
    "в понедельник": "2026-11-16", "в среду": "2026-11-18", "в пятницу": "2026-11-20", "В воскресенье": "2026-11-15",
    "17 ноября": "2026-11-17", "3 декабря": "2026-12-03", "17.11": "2026-11-17", "20 числа": "2026-11-20",
    "5 числа": "2026-12-05", "10 января": "2027-01-10", "1 мая": "2027-05-01", "5 марта": "2027-03-05",
}.items():
    assert str(resolve_date(words, NOW)) == expected, (words, resolve_date(words, NOW))
for words in ("через неделю", "в 12", "", "17 штук"):
    assert resolve_date(words, NOW) is None, words
for words in ("31 ноября", "30 февраля", "17.13"):
    try:
        resolve_date(words, NOW)
        raise AssertionError(words)
    except NoSuchDate:
        pass

for words, expected in {
    "в 10": "10:00", "к 11": "11:00", "в 3": "15:00", "часов в 6 вечера": "18:00", "в 3 часа дня": "15:00",
    "в 3 часа ночи": "03:00", "в 9 утра": "09:00", "14.30": "14:30", "в 12:05": "12:05", "в 19": "19:00",
    "в 25:00": None, "полпятого вечера": None, "в полдень": None, "": None,
}.items():
    assert resolve_time(words) == expected, (words, resolve_time(words))

for raw in ("89001234567", "+7 900 123-45-67", "8 (900) 123 45 67", "9001234567", "+79001234567"):
    assert normalize_phone(raw) == "+79001234567", raw
assert normalize_phone("+77777777777") == "+77777777777"  # формат важен, а не "красота" номера
for raw in ("12345", "890012345", "8900123456", "890012345678", "нет телефона", "+1 900 123 45 67"):
    assert normalize_phone(raw) is None, raw
assert find_phone("мой номер 8 (900) 123-45-67, звоните после 18:00") == "+79001234567"
assert find_phone("заказ 1542, приду 17.11 в 12:30") is None
assert explicit_time("в среду в 9:05") == ("09:05", False)
assert explicit_time("в среду 12:333333") == (None, True)
assert explicit_time("в 25:00") == (None, True)
assert explicit_time("в среду в 12") == (None, False)

# Запись за три сообщения: воскресенье отклоняется, потом время исправляют и называют контакты.
# Порядок вызовов модели: классификатор, извлечение, живая часть ответа (в первом сообщении и после вопроса клиента).
bot, storage = make(
    "booking",
    '{"device": "ноутбук", "problem": "не включается", "date_words": "в воскресенье", "date": "2026-11-15", "time_words": "в 12", "time": "12:00", "client_name": null, "phone": null, "cancel": false}',
    "Возможно, дело в блоке питания.",
    '{"device": "ноутбук", "problem": "не включается", "date_words": "в субботу", "date": "2026-11-19", "time_words": "в 12", "time": "12:00", "client_name": null, "phone": null}',
    'Вот JSON: {"device": null, "problem": null, "date": null, "time": null, "client_name": "Иван", "phone": "89001234567"}',
)
reply = bot.handle("s1", "ноутбук не включается, можно в воскресенье в 12?")
assert reply.startswith("Здравствуйте! Возможно, дело в блоке питания. 15 ноября (воскресенье) у нас выходной."), reply
assert storage.load_session("s1")["fields"] == {"device": "ноутбук", "problem": "не включается", "time": "12:00"}
assert bot.handle("s1", "тогда в субботу в 12") == "Как к вам обращаться?"  # без приветствия и без вызова модели для ответа
assert storage.load_session("s1")["asking"] == "client_name"
assert "Администратор: Возможно, дело в блоке питания" in bot.llm.last[1]["content"]  # модель видит весь диалог
reply = bot.handle("s1", "Иван, 89001234567")
assert "14 ноября (суббота) в 12:00" in reply, reply  # дату по словам "в субботу" посчитал код, а не модель
assert storage.get_records("booking") == [{
    "id": 1, "device": "ноутбук", "problem": "не включается",
    "time": "12:00", "date": "2026-11-14", "client_name": "Иван", "phone": "+79001234567",
}]
assert storage.load_session("s1") == {"greeted": True, "bookings": [1]}  # диалог закрыт, следующее сообщение пойдет в классификатор

# Клиент спрашивает о своей записи, переносит ее и потом отменяет
bot.llm.answers += ["my_booking", "my_booking",
                    '{"date_words": "во вторник", "time_words": "в 15", "time": "15:00"}', "my_booking", "my_booking"]
reply = bot.handle("s1", "что с моей записью?")
assert reply == "Ваша запись №1: ноутбук, 14 ноября (суббота) в 12:00. Запись действует, ждем вас.", reply
assert "уже есть запись" in bot.llm.last[1]["content"]  # классификатор получил подсказку
assert bot.handle("s1", "можно перенести на другой день?").endswith("В какой день вам удобно подойти?")
assert storage.get_record(1)["status"] == "cancelled"
reply = bot.handle("s1", "во вторник в 15")  # устройство, имя и телефон повторно не спрашиваем
assert "17 ноября (вторник) в 15:00" in reply and "Номер записи: 2" in reply, reply
assert storage.get_record(2)["phone"] == "+79001234567" and "status" not in storage.get_record(2)
assert bot.handle("s1", "планы изменились, отмените запись") == (
    "Запись №2 на 17 ноября (вторник) в 15:00 отменена. Если захотите записаться снова, напишите.")
assert storage.get_record(2)["status"] == "cancelled"
assert "Не нашел вашей записи" in bot.handle("s1", "отмените запись")  # отменять больше нечего
assert storage.get_records("handoff") == [{"id": 3, "text": "отмените запись"}]

# Чужую запись по номеру отменить нельзя
bot.llm.answers += ["my_booking"]
assert "Не нашел вашей записи" in bot.handle("чужой", "отмените запись 1")

# Описание поломки без просьбы о записи: причина, предложение записаться, вопрос
bot, storage = make("booking", '{"device": "телефон", "problem": "быстро разряжается"}', "Скорее всего, изношен аккумулятор.")
assert bot.handle("s0", "телефон стал быстро разряжаться") == (
    "Здравствуйте! Скорее всего, изношен аккумулятор. Если хотите, запишу вас на диагностику. В какой день вам удобно подойти?")

# Из свободного текста модели убираем китайский и фразы про день и время визита
bot, storage = make("booking", '{"device": "тв", "problem": "полосы"}',
                    "Возможно, матрица или主板。请确保。 Ждем вас 15 марта в 15:00. Дело в important-контроллере. Диагностика 1000 руб.")
assert bot.handle("s10", "тв показывает полосы") == (
    "Здравствуйте! Диагностика 1000 руб. Если хотите, запишу вас на диагностику. В какой день вам удобно подойти?")
bot, storage = make("booking", '{"device": "тв", "problem": "полосы"}', "В субботу работаем с 11:00 до 17:00.")
assert "В субботу работаем с 11:00 до 17:00." in bot.handle("s11", "тв полосы. вы в субботу работаете?")

# Прошедшее время и отмена
bot, storage = make(
    "booking", '{"device": "тв", "date_words": "сегодня", "date": "2026-11-13", "time_words": "в 11", "time": "11:00"}',
    '{"cancel": true}')  # поломку клиент не описал, поэтому живую часть ответа модель не пишет
assert "прошло" in bot.handle("s2", "тв, сегодня в 11")
assert "новую запись не оформляю" in bot.handle("s2", "ладно, не надо")
assert storage.get_records("booking") == []

# День без времени: время не выдумываем, а спрашиваем; "9:00" вне часов работы
bot, storage = make(
    "booking",
    '{"device": "тв", "problem": "полосы", "date_words": "в понедельник", "date": "2026-11-16", "time": null}',
    "Возможно, матрица.",
    '{"time_words": "в 9", "time": null}',  # время по словам клиента считает код, даже если модель его не дала
)
assert bot.handle("s7", "тв показывает полосы, приду в понедельник").endswith("В какое время вам удобно подойти?")
assert bot.handle("s7", "в 9").startswith("16 ноября (понедельник) записываем с 10:00 до 19:30 (работаем до 20:00).")
assert storage.load_session("s7")["fields"]["date"] == "2026-11-16"
assert storage.load_session("s7")["asking"] is None

# Дата без цитаты клиента считается выдуманной
bot, storage = make("booking", '{"device": "тв", "problem": "полосы", "date_words": null, "date": "2026-11-13", "time": null}', "Ок.")
assert bot.handle("s8", "тв показывает полосы").endswith("В какой день вам удобно подойти?")

# Неверный телефон не принимается
full = '{"device": "тв", "problem": "полосы", "date_words": "завтра", "time_words": "в 12", "time": "12:00", "client_name": "Петр", "phone": "%s"}'
bot, storage = make("booking", full % "12345", "Ок.", full % "8 900 123 45 67")
assert "должно быть 11 цифр" in bot.handle("s9", "тв полосы, завтра в 12, Петр, 12345")
bot.llm.answers.insert(0, full % "null")
assert "должно быть 11 цифр" in bot.handle("s9", "не помню")  # бот ждал телефон, а его нет
assert storage.get_records("booking") == []
assert "Записал" in bot.handle("s9", "8 900 123 45 67")
assert storage.get_records("booking")[0]["phone"] == "+79001234567"

# Странные день и время получают понятный ответ, а не молчаливый повтор вопроса
start = '{"device": "тв", "problem": "полосы"}'
bot, storage = make("booking", start, "Ок.",
                    '{"date_words": "в среду", "time_words": "12:333333", "time": "12:33"}',
                    '{"time_words": "в 25:00", "time": "25:00"}',
                    '{"time_words": null, "time": null}',
                    '{"time_words": "в 3 часа ночи", "time": "03:00"}',
                    '{"date_words": "вчера", "time_words": "в 12", "time": "12:00"}',
                    '{"date_words": "1 января 2030 года", "date": "2030-01-01"}',
                    '{"date_words": "31 февраля", "date": "2027-03-03"}',
                    '{"date_words": null, "date": null, "cancel": true}',
                    '{"date_words": "в субботу", "date": "2026-11-14"}',
                    '{"date_words": "сегодня"}',
                    '{"cancel": true}')
bot.handle("o1", "тв показывает полосы")
assert bot.handle("o1", "в среду 12:333333").startswith("Не понял время.")  # день при этом запомнили
assert storage.load_session("o1")["fields"]["date"] == "2026-11-18"
assert bot.handle("o1", "в 25:00").startswith("Не понял время.")
assert bot.handle("o1", "ну примерно").startswith("Подскажите, пожалуйста, время визита")
assert bot.handle("o1", "в 3 часа ночи").startswith("18 ноября (среда) записываем с 10:00 до 19:30")
assert bot.handle("o1", "вчера в 12").startswith("Это время уже прошло.")
assert bot.handle("o1", "1 января 2030 года").startswith("Так далеко вперед не записываем, только на ближайшие 30 дней.")
assert bot.handle("o1", "31 февраля").startswith("Такого числа нет в календаре.")  # догадку модели (3 марта) не берем
assert bot.handle("o1", "когда рак на горе свистнет").startswith("Подскажите, пожалуйста, день визита")  # это не отказ от записи
assert bot.handle("o1", "в субботу") == "Как к вам обращаться?"  # время 12:00 из сообщения "вчера в 12" осталось и к субботе подходит
# Время названо раньше, потом клиент меняет день на сегодня: старое время уже прошло, спрашиваем заново без упреков
storage.save_session("o1", {**storage.load_session("o1"), "fields": {"device": "тв", "problem": "полосы", "date": "2026-11-14", "time": "11:00"}})
assert bot.handle("o1", "запиши меня сегодня тогда") == "В какое время вам удобно подойти?"
assert storage.load_session("o1")["fields"]["date"] == "2026-11-13"
assert "новую запись не оформляю" in bot.handle("o1", "передумал, не надо")

# Вечером на сегодня уже не записываем
late = Orchestrator(ScriptedLLM("booking", '{"device": "тв", "problem": "полосы", "date_words": "сегодня"}', "Ок."),
                    SQLiteStorage(":memory:"), profile, clock=lambda: datetime(2026, 11, 13, 19, 45))
assert "Сегодня принять уже не успеем, работаем до 20:00." in late.handle("o2", "тв полосы, можно сегодня?")

# После общего вопроса агент записи знает, о каком устройстве шла речь.
# На "запиши меня" модель для живой части не вызывается и запись повторно не предлагается.
bot, storage = make("other", "Диагностика телефона стоит 500 руб.", "booking", '{"device": "телефон"}',
                    '{"problem": "не работает экран"}', "Возможно, поврежден дисплей.")
bot.handle("o3", "сколько будет стоить починить телефон?")
assert bot.handle("o3", "да, запиши меня на диагностику") == "Что случилось с устройством?"
# а когда клиент описал поломку, бот отвечает по сути
assert bot.handle("o3", "не работает экран") == "Возможно, поврежден дисплей. В какой день вам удобно подойти?"
assert "Клиент: сколько будет стоить починить телефон?" in bot.llm.last[1]["content"]  # контекст дошел до модели
assert storage.load_session("o3")["fields"] == {"device": "телефон", "problem": "не работает экран"}

# Статус: номер спрашиваем, даты из текста за номер не принимаем
bot, storage = make("status")
storage.add_order(1542, "ноутбук Asus", "в ремонте")
assert "номер заказа" in bot.handle("s3", "что с моим ноутбуком?")
assert bot.handle("s3", "1542") == "Заказ №1542 (ноутбук Asus): в ремонте."
assert storage.get_records("status_request")[-1] == {"id": storage.get_records("status_request")[-1]["id"], "order": 1542, "status": "в ремонте"}
bot, storage = make("status")
storage.add_order(87, "кофемашина", "готов к выдаче")
assert bot.handle("s4", "сдавал 13 ноября, квитанция 87") == "Здравствуйте! Заказ №87 (кофемашина): готов к выдаче."

# Номер не находится: после двух попыток передаем человеку
bot, storage = make("status")
assert "не нашел" in bot.handle("s5", "заказ 999")
assert "не нашел" in bot.handle("s5", "999!")
assert "администратору" in bot.handle("s5", "999")

# Жалоба, общий вопрос и непонятный ответ классификатора
bot, storage = make("complaint", "yes", "other", "Диагностика ноутбука стоит 800 руб.", "ерунда", "Привет! Рад помочь.")
assert "Расскажите, пожалуйста, что случилось" in bot.handle("s6", "Хочу оставить жалобу")  # короткое обращение: просим подробности
assert "№1" in bot.handle("s6", "после ремонта экран снова не работает")
assert storage.get_records("complaint") == [{"id": 1, "text": "Хочу оставить жалобу после ремонта экран снова не работает"}]
reply = bot.handle("s6", "сколько стоит диагностика ноутбука?")
assert reply == "Диагностика ноутбука стоит 800 руб. " + profile["messages"]["can_do"], reply  # второй раз не здороваемся
assert "800 руб." in bot.llm.last[0]["content"] and "вс выходной" in bot.llm.last[0]["content"]  # справка в промпте
assert bot.handle("s6", "спасибо").startswith("Рад помочь.")
# Жалоба без сути не регистрируется: бот дважды просит подробности и заканчивает диалог
bot, storage = make("complaint", "no", "no")
bot.handle("c1", "Хочу оставить жалобу")
assert bot.handle("c1", "сделали ерунду").startswith("Понимаю, что вы недовольны.")
assert bot.handle("c1", "все плохо").startswith("Без описания проблемы оформить обращение не получится.")
assert storage.get_records("complaint") == [] and storage.load_session("c1") == {"greeted": True}

# То, что не является техникой, на диагностику не записываем
bot, storage = make("booking", '{"device": "мяч", "device_supported": false, "problem": "сдулся"}',
                    '{"device": "духовка", "device_supported": true, "problem": "не греет"}', "Возможно, тэн.")
assert bot.handle("d1", "бейсбольный мячик сдулся") == (
    "Здравствуйте! К сожалению, такое мы не ремонтируем. Чиним смартфоны, ноутбуки, планшеты, телевизоры и бытовую технику. "
    "Какое устройство нужно посмотреть?")
assert "device" not in storage.load_session("d1")["fields"]
# отказ лежит в базе с причиной: скрипт эксперимента отличит его от сбоя, после которого записи тоже нет
assert [(r["reason"], r["device"]) for r in storage.get_records("refusal")] == [("device_invalid", "мяч")]
assert bot.handle("d1", "тогда духовка, не греет").startswith("Возможно, тэн.")
bot, storage = make("booking", '{"device": null, "device_supported": false, "problem": "порвалась по шву"}',
                    "booking", '{"device": null, "device_supported": false, "problem": null}')
assert "такое мы не ремонтируем" in bot.handle("d2", "куртка порвалась по шву")
assert bot.handle("d3", "Хочу записаться на диагностику") == "Здравствуйте! Какое устройство нужно посмотреть?"  # ничего не описано: не отказываем
assert len(storage.get_records("refusal")) == 1  # отказ только за куртку, на "хочу записаться" отказа нет

# Свободное время считает код: занятый час пропадает из списка, второго клиента на него не записываем
bot, storage = make("other", "booking", '{"device": "тв", "problem": "полосы", "date_words": "завтра", "time_words": "в 12", "time": "12:00"}', "Ок.",
                    '{"date_words": "завтра", "time_words": "в 12:30"}', '{"time_words": "в 13"}')
assert free_times(storage, profile, NOW.date(), NOW) == ["13:00", "14:00", "15:00", "16:00", "17:00", "18:00", "19:00"]  # сейчас 12:00
storage.add_record("booking", {"date": "2026-11-14", "time": "12:00"})
storage.add_record("booking", {"date": "2026-11-14", "time": "15:00", "status": "cancelled"})
slots = free_slots_text(storage, profile, NOW)
assert slots.startswith("Ближайшее свободное время: 13 ноября (пятница): с 13:00 до 19:00; "
                        "14 ноября (суббота): 11:00, 13:00, 14:00, 15:00, 16:00; 16 ноября (понедельник): с 10:00 до 19:00"), slots
assert bot.handle("f1", "привет, какие места для записи свободны?").startswith("Здравствуйте! Ближайшее свободное время: 13 ноября")
reply = bot.handle("f1", "тв полосы, запишите на завтра в 12")
assert "На 14 ноября (суббота) в 12:00 уже есть запись. Свободно: 11:00, 13:00, 14:00, 15:00, 16:00." in reply, reply
assert "уже есть запись" in bot.handle("f1", "в 12:30")  # полчаса спустя мастер еще занят
assert bot.handle("f1", "в 13") == "Как к вам обращаться?"
# день уже выбран: на вопрос о свободном времени показываем этот день, а имя берем из ответа, даже если модель его не выделила
bot.llm.answers += ['{"client_name": null}', '{"client_name": null, "phone": null}']
assert bot.handle("f1", "а какое еще время свободно?") == (
    "Ближайшее свободное время: 14 ноября (суббота): 11:00, 13:00, 14:00, 15:00, 16:00. Как к вам обращаться?")
assert "Ближайшее свободное время" not in "".join(storage.load_session("f1")["history"])  # в историю для модели перечень дней не попадает
assert "Записал вас" in bot.handle("f1", "Данил, 89991234567")
assert storage.get_records("booking")[-1]["client_name"] == "Данил"

# "Когда можно подойти?" модель процитировала как день и время: показываем свободное время, а не "Не понял, на какой день"
bot, storage = make("booking", '{"device": "ноутбук", "problem": "не включается", "date_words": "Когда можно подойти", "time_words": "когда"}',
                    "Возможно, дело в контроллере питания.")
reply = bot.handle("w1", "Ноутбук не включается после разрядки. Когда можно подойти?")
assert "Ближайшее свободное время: 13 ноября" in reply and reply.endswith("В какой день вам удобно подойти?"), reply
assert "Не понял" not in reply and storage.load_session("w1")["asking"] == "date"
print("ok")
