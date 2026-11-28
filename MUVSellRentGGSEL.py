# -*- coding: utf-8 -*-
"""MUVSell Rent для GGSEL — аренда Steam-аккаунтов и оффлайн-игры MUVSell в вашем магазине GGSEL.

Три способа запуска:
  1. Lovsel: «Плагины → Разработчикам → Создать плагин» → выберите этот файл → «Создать и тестировать у себя».
     API-ключ MUVSell — в настройках плагина, привязки товаров — в разделе «Привязки».
  2. Без Lovsel, на любом компьютере, VPS или хостинге с Python 3.9+: положите рядом MUVSellRentGGSEL_standalone.py
     и запустите  python MUVSellRentGGSEL_standalone.py  (он сам входит в GGSEL Seller API).
  3. Любой другой бот для GGSEL: импортируйте этот модуль и отдайте ядру свой «хост» (класс Host ниже) —
     core = Core(MyHost()); вызывайте core.on_order(номер_заказа), core.on_message(chat_id, text) и раз в 30 с core.tick().

Как работает: покупатель оплатил привязанный оффер GGSEL → плагин берёт аренду на MUVSell (с вашего баланса или
по подписке) → присылает логин и пароль в чат заказа. В чате покупатель пишет !код, !время, !данные, !продлить,
!офлайн, !помощь. За 10 минут до конца аренды — предупреждение, по окончании — сообщение. Нет свободных
аккаунтов — оффер ставится на паузу и включается, когда аккаунт освободится.

GTA 6 на PS5 (с 0.3.0): привяжите товар к «GTA 6 (PS5)» — после оплаты плагин берёт аренду PS5 на MUVSell и просит
покупателя прислать в чат 6 цифр с экрана входа PS5 (или ссылку из QR-кода), подтверждает вход и сообщает начало
и конец аренды.

Автовыставление (с 0.2.0): плагин сам создаёт товары GGSEL для выбранных игр MUVSell — название, описание, инструкция,
обложка игры, цена с вашей наценкой и выбор срока аренды — и сразу их привязывает."""

import base64
import hashlib
import math
import re
import threading
import time
from datetime import datetime, timedelta, timezone

MANIFEST = {
    "id": "muvsell.rent-ggsel",
    "name": "MUVSell Rent — аренда Steam",
    "version": "0.3.0",
    "author": "MUVSell",
    "description": "Аренда Steam-аккаунтов, GTA 6 на PS5 и оффлайн-игры MUVSell в магазине GGSEL: выдача в чат заказа, коды Steam Guard, вход на PS5 по коду, продление, пауза офферов без аккаунтов.",
    "category": "delivery",
    "marketplace": "ggsel",
    "permissions": ["orders.read", "chats.read", "chats.write", "products.read", "products.write",
                    "marketplace.api", "storage", "network", "notifications"],
    "capabilities": ["web_ui", "settings", "events", "background"],
    "homepage": "https://muvsell.store",
}
NAME = "MUVSell Rent (GGSEL)"
VERSION = "0.3.0"
DESCRIPTION = "Перепродажа аренды Steam, GTA 6 на PS5 и оффлайн-игр MUVSell на GGSEL: выдача в чат заказа, вход на PS5 по коду из чата, коды Steam Guard, продление, пауза офферов без аккаунтов, автовыставление товаров с обложками и сроками. Плагин Lovsel или запуск на своём ПК/VPS с Python."
CHANGELOG = "0.3.0: перекуп GTA 6 на PS5 — привязка и автовыставление товара «GTA 6 (PS5)», покупатель присылает в чат код входа с экрана PS5 (или ссылку QR), плагин подтверждает вход, сообщает начало, напоминание и конец аренды; пауза товара, когда все консоли заняты. 0.2.2: файл проходит проверку Lovsel при загрузке (точка входа app = WebPlugin(...) на верхнем уровне). 0.2.1: команды !данные, !офлайн и !код отвечают только по заказам этого чата (раньше — и по другим заказам с той же почтой). 0.2.0: автовыставление — плагин сам создаёт товары GGSEL для игр MUVSell: название, описание, инструкция, обложка, цена с вашей наценкой и выбор срока аренды; товар сразу привязан. 0.1.0: первая версия."
COMPAT = "Lovsel / Python 3.9+"

SITE = "https://muvsell.store"
MIRROR = "https://cold-band-9582.manimanimanimani4444.workers.dev"  # Cloudflare → SITE, если хостинг не достаёт до РФ
API_BASE = "/api/v1"
GG_V1 = "https://seller.ggsel.com/api_sellers/api"
GG_V2 = "https://seller.ggsel.com/api_sellers/v2"
MSK = timezone(timedelta(hours=3))
TICK_SEC = 30
STOCK_SEC = 180        # наличие на MUVSell → пауза/включение офферов
PRICE_SEC = 1800       # цены по наценке
REFUND_SEC = 600       # возврат на GGSEL → аренда завершается
PENDING_MAX_SEC = 7200  # заказ создан, но не оплачен — ждём оплату столько
OFF_MAX_QTY = 5

DEFAULTS = {
    "enabled": True,          # автовыдача
    "muvsell_key": "",        # API-ключ MUVSell (профиль → API)
    "pay": "auto",            # чем платить на MUVSell: auto | rub | usd
    "auto_stock": True,       # пауза офферов без свободных аккаунтов
    "warn_minutes": 10,       # предупредить до конца аренды
    "ext_minutes": 30,        # «!продлить» → следующая покупка этой игры в течение N мин продлит тот же аккаунт
    "notify_sales": True,     # сообщать продавцу о каждой выдаче
    "list_terms": ["1", "6", "24", "72"],  # автовыставление: сроки аренды (часы) на выбор покупателю
    "list_markup": 30,        # автовыставление: наценка к цене MUVSell, %
    "list_category": 0,       # автовыставление: ID категории GGSEL, если своя категория игры не нашлась
}

LIST_MAX = 30  # игр за один запуск автовыставления
GTA_GAME_ID = "gta6-ps5"  # аренда GTA 6 на PS5 (API /psn): своя «игра» в списке аренды
GTA_NAME = "GTA 6 (PS5)"
GTA_ALT = ("GTA 6", "Grand Theft Auto VI", "GTA VI")  # для поиска категории площадки
PSN_LIVE = ("await_code", "approving", "active", "ending")
PSN_MAX_HOURS = 720
PSN_STATE = {"await_code": ("Ждёт код PS5", "warning"), "approving": ("Проверяю вход", "warning"),
             "active": ("Идёт", "success"), "ending": ("Завершается", "neutral"), "done": ("Завершена", "neutral"),
             "refunded": ("Возврат — нет кода", "danger")}
GTA_SAVES = ("На аккаунте есть подписка PS Plus: прогресс можно сохранять и загружать в облако PS Plus. Облако общее "
             "для аккаунта — другие арендаторы могут перезаписать сохранения.",
             "The account has PS Plus: you can save progress and upload saves to PS Plus cloud storage. The cloud is shared "
             "by the account, so other renters may overwrite those saves.")
GTA_ABOUT = "Аренда GTA 6 Ultimate Edition на PlayStation 5. Вход на вашей PS5 по коду с экрана консоли."
TERMS = {1: ("1 час", "1 hour"), 6: ("6 часов", "6 hours"), 12: ("12 часов", "12 hours"), 24: ("1 день", "1 day"),
         72: ("3 дня", "3 days"), 168: ("7 дней", "7 days"), 336: ("14 дней", "14 days"), 720: ("30 дней", "30 days")}
LISTING = {  # тексты автовыставленных товаров (ru, en): без ссылок и контактов — их не пропускает модерация
    "rent_title": ("{game} — аренда Steam-аккаунта", "{game} — Steam account rental"),
    "rent_desc": ("Аренда Steam-аккаунта с игрой {game}: играете со своего ПК в Steam на выбранный срок.\n\n{about}"
                  "Как проходит аренда:\n• логин и пароль приходят в чат заказа автоматически сразу после оплаты;\n"
                  "• код Steam Guard — напишите в чат !код;\n• за 10 минут до конца придёт напоминание;\n"
                  "• продлить этот же аккаунт — напишите !продлить и купите товар ещё раз.\n\n"
                  "Важно: аккаунт общий — не меняйте пароль, почту и настройки, не используйте читы.",
                  "Rent a Steam account with {game}: play on your own PC in Steam for the chosen term.\n\n{about}"
                  "How it works:\n• login and password arrive in the order chat right after payment;\n"
                  "• Steam Guard code — type !code in the chat;\n• you get a reminder 10 minutes before the end;\n"
                  "• to extend the same account — type !extend and buy the item again.\n\n"
                  "Important: the account is shared — don't change the password, email or settings, no cheats."),
    "rent_instr": ("Данные для входа придут в чат заказа сразу после оплаты. Команды в чате: !код — код Steam Guard, "
                   "!время — сколько осталось, !данные — логин и пароль ещё раз, !продлить — продлить, !помощь — все команды.",
                   "Login details arrive in the order chat right after payment. Chat commands: !code — Steam Guard code, "
                   "!time — time left, !data — login and password again, !extend — extend, !help — all commands."),
    "psn_title": ("GTA 6 Ultimate Edition PS5 — аренда аккаунта", "GTA 6 Ultimate Edition PS5 — account rental"),
    "psn_desc": ("Аренда GTA 6 Ultimate Edition для PlayStation 5 на выбранный срок — играете на своей PS5.\n\n"
                 "Как проходит аренда:\n• после оплаты на PS5 выберите «Добавить пользователя» → «Играть как гость» → "
                 "«Войти другим способом»;\n• пришлите в чат заказа 6 цифр с экрана PS5 или ссылку из QR-кода — вход "
                 "подтвердится примерно за минуту, экран входа не закрывайте;\n• срок начинается после входа, за 10 минут "
                 "до конца придёт напоминание;\n• по окончании аккаунт выйдет с консоли.\n\n" + GTA_SAVES[0] + "\n\n"
                 "Нужны PS5 и интернет. Не меняйте настройки аккаунта, не совершайте на нём покупки и не присылайте "
                 "пароль от своего PSN.",
                 "Rent GTA 6 Ultimate Edition for PlayStation 5 for the chosen term — you play on your own PS5.\n\n"
                 "How it works:\n• after payment choose Add User > Play as a Guest > Sign In Another Way on your PS5;\n"
                 "• send the 6-digit code from the PS5 screen or the QR-code link to the order chat — sign-in is confirmed "
                 "in about a minute, keep the sign-in screen open;\n• the term starts after sign-in, you get a reminder "
                 "10 minutes before the end;\n• when it ends, the account is signed out of the console.\n\n" + GTA_SAVES[1] +
                 "\n\nYou need a PS5 and an internet connection. Don't change the account settings, don't make purchases "
                 "on it and never send the password of your own PSN account."),
    "psn_instr": ("После оплаты: PS5 → «Добавить пользователя» → «Играть как гость» → «Войти другим способом», затем "
                  "пришлите в чат заказа 6 цифр с экрана или ссылку из QR-кода. !время — сколько осталось.",
                  "After payment: PS5 > Add User > Play as a Guest > Sign In Another Way, then send the 6-digit code from "
                  "the screen or the QR-code link to the order chat. !time — time left."),
    "off_title": ("{game} — Steam-аккаунт навсегда (оффлайн)", "{game} — lifetime Steam account (offline)"),
    "off_desc": ("Игра {game} навсегда на общем Steam-аккаунте — в оффлайн-режиме Steam.\n\n{about}"
                 "Как играть:\n1. После оплаты логин и пароль придут в чат заказа.\n2. Войдите в Steam; код Steam Guard — "
                 "напишите в чат !код.\n3. Установите игру и один раз запустите её.\n4. Steam → «Перейти в автономный "
                 "режим» — и играйте оффлайн сколько угодно.\n\nВажно: аккаунт общий — не меняйте пароль, почту и настройки.",
                 "{game} forever on a shared Steam account — in Steam offline mode.\n\n{about}"
                 "How to play:\n1. Login and password arrive in the order chat after payment.\n2. Log in to Steam; Steam Guard "
                 "code — type !code in the chat.\n3. Install the game and run it once.\n4. Steam → «Go Offline» and play "
                 "offline as long as you like.\n\nImportant: the account is shared — don't change the password, email or settings."),
    "off_instr": ("Данные придут в чат заказа сразу после оплаты. Код Steam Guard — !код, данные ещё раз — !офлайн.",
                  "Login details arrive in the order chat after payment. Steam Guard code — !code, data again — !offline."),
}

TEXTS = {
    "ru": {
        "delivery": ("🎮 {game} — аккаунт готов!\n\n👤 Логин: {login}\n🔑 Пароль: {password}\n"
                     "⏳ Срок: {hours} ч. — до {expires} (МСК)\n\n"
                     "🔐 Код Steam Guard — напишите сюда !код\n⌛ Сколько осталось — !время\n📋 Все команды — !помощь\n\n"
                     "🔄 Продлить этот же аккаунт: напишите !продлить и в течение {ext} мин купите этот товар ещё раз.\n"
                     "Хорошей игры! 🎯"),
        "extended": ("✅ Готово! Аренда {game} продлена на {hours} ч.\n👤 Аккаунт тот же: {login} — вход без изменений.\n"
                     "🕒 Играйте до {expires} (МСК)"),
        "ext_wait": ("🔄 Хорошо! Купите этот же товар ещё раз в течение {ext} мин — время добавится к аккаунту {login}, "
                     "новый аккаунт выдаваться не будет."),
        "ext_none": "🔎 Продлевать нечего: активной аренды не вижу.",
        "code": "🔐 Код Steam Guard для {login}: {code}\n⏱ Действует ещё ~{ttl} сек. — вводите сразу.",
        "code_which": "👥 У вас несколько аккаунтов — уточните логин: !код логин\n{logins}",
        "code_fail": "⚠️ Код сейчас не получить — продавец уже в курсе и поможет вручную.",
        "no_guard": "🔓 Для {login} код Steam Guard не нужен — входите по логину и паролю.",
        "time_left": "⌛ {game} ({login}): осталось {left} — до {expires} (МСК)",
        "creds": "👤 {game}\nЛогин: {login}\nПароль: {password}\n🕒 До {expires} (МСК)",
        "warn": ("⏳ Аренда {game} ({login}) закончится через {left}.\n"
                 "Продлить этот же аккаунт: напишите !продлить и купите товар ещё раз."),
        "ended": ("🏁 Аренда {game} ({login}) завершена — доступ к аккаунту закрыт.\n"
                  "Спасибо, что были с нами! Понравилось — будем рады отзыву 💚"),
        "refunded": "↩️ По заказу оформлен возврат — аренда {game} ({login}) завершена.",
        "no_rental": "🔎 Не вижу у вас активной аренды. Если только что оплатили — подождите минуту и повторите.",
        "problem": ("⚠️ Автовыдача не сработала — продавец уже получил уведомление и скоро всё выдаст вручную. "
                    "Спасибо за терпение!"),
        "off_delivery": ("💿 {game} — игра навсегда, аккаунт готов!\n\n👤 Логин: {login}\n🔑 Пароль: {password}\n\n"
                         "Как играть:\n1️⃣ Войдите в Steam с этими данными. Код Steam Guard — напишите !код {login}\n"
                         "2️⃣ Установите {game} и один раз запустите её.\n"
                         "3️⃣ Steam → «Перейти в автономный режим» — и играйте оффлайн сколько угодно.\n\n"
                         "⚠️ Аккаунт общий: не меняйте пароль, почту и настройки.\n📋 Данные ещё раз — !офлайн"),
        "off_creds": "💿 {game}\nЛогин: {login}\nПароль: {password}\nКод Steam Guard — !код {login}",
        "off_none": "🔎 Не вижу у вас оффлайн-игр. Если только что оплатили — подождите минуту и повторите.",
        "help": ("📋 Команды:\n!код — код Steam Guard (несколько аккаунтов: !код логин)\n!время — сколько осталось\n"
                 "!данные — логин и пароль ещё раз\n!продлить — продлить этот же аккаунт\n!офлайн — оффлайн-игры навсегда\n"
                 "GTA 6 на PS5 — пришлите 6 цифр с экрана входа PS5 или ссылку из QR-кода"),
        "psn_prompt": ("🎮 GTA 6 на PS5 — заказ принят!\n\n"
                       "На консоли: «Добавить пользователя» → «Играть как гость» → «Войти другим способом».\n"
                       "Пришлите сюда 6 цифр с экрана PS5 или ссылку из QR-кода. Не закрывайте экран входа, пока вход "
                       "не подтвердится.\n\n⏳ Код жду {wait} мин. Срок аренды ({hours} ч) начнётся после входа.\n"
                       "⚠️ Не присылайте пароль от своего PSN.\n\n💾 {saves}"),
        "psn_checking": "🔐 Код принят — подтверждаю вход на PS5, обычно около минуты. Не закрывайте экран входа.",
        "psn_bad_code": "⚠️ Код не принят: {why}\nОбновите код на экране PS5 и пришлите новый — 6 цифр или ссылку из QR-кода.",
        "psn_busy": "⚠️ Сейчас не могу проверить код. Пришлите его ещё раз через минуту.",
        "psn_retry": "⚠️ Вход не подтвердился. Обновите код на экране PS5 и пришлите новый код или ссылку из QR-кода.",
        "psn_active": "✅ Вход подтверждён — GTA 6 готова к запуску!\n🕒 Аренда до {expires} (МСК). Сколько осталось — !время",
        "psn_warn": "⏳ Аренда GTA 6 на PS5 закончится через {left}. После этого аккаунт выйдет с консоли.",
        "psn_ended": "🏁 Аренда GTA 6 на PS5 завершена — аккаунт выйдет с консоли. Спасибо! Будем рады отзыву 💚",
        "psn_refunded": "⌛ Время для входа истекло — аренда GTA 6 отменена. Продавец оформит возврат.",
        "psn_time": "⌛ GTA 6 (PS5): осталось {left} — до {expires} (МСК)",
        "psn_wait": "🎮 GTA 6 (PS5): жду код входа — 6 цифр с экрана PS5 или ссылку из QR-кода.",
    },
    "en": {
        "delivery": ("🎮 {game} — your account is ready!\n\n👤 Login: {login}\n🔑 Password: {password}\n"
                     "⏳ Term: {hours} h — until {expires} (MSK)\n\n"
                     "🔐 Steam Guard code — type !code here\n⌛ Time left — !time\n📋 All commands — !help\n\n"
                     "🔄 To extend this account: type !extend and buy this item again within {ext} min.\nHave fun! 🎯"),
        "extended": ("✅ Done! {game} rental extended by {hours} h.\n👤 Same account: {login}.\n"
                     "🕒 Play until {expires} (MSK)"),
        "ext_wait": "🔄 OK! Buy this item again within {ext} min — the time will be added to {login}.",
        "ext_none": "🔎 Nothing to extend: no active rental found.",
        "code": "🔐 Steam Guard code for {login}: {code}\n⏱ Valid for ~{ttl} s — enter it now.",
        "code_which": "👥 You have several accounts — add the login: !code login\n{logins}",
        "code_fail": "⚠️ Can't get the code right now — the seller has been notified and will help.",
        "no_guard": "🔓 {login} doesn't need a Steam Guard code — use login and password.",
        "time_left": "⌛ {game} ({login}): {left} left — until {expires} (MSK)",
        "creds": "👤 {game}\nLogin: {login}\nPassword: {password}\n🕒 Until {expires} (MSK)",
        "warn": "⏳ Your {game} rental ({login}) ends in {left}. To extend it: type !extend and buy the item again.",
        "ended": "🏁 Your {game} rental ({login}) has ended. Thank you! A review would mean a lot 💚",
        "refunded": "↩️ The order was refunded — the {game} rental ({login}) has ended.",
        "no_rental": "🔎 No active rental found. If you've just paid, wait a minute and try again.",
        "problem": "⚠️ Automatic delivery failed — the seller has been notified and will deliver manually soon.",
        "off_delivery": ("💿 {game} — lifetime offline game, account ready!\n\n👤 Login: {login}\n🔑 Password: {password}\n\n"
                         "1️⃣ Log in to Steam. Steam Guard code — type !code {login}\n2️⃣ Install {game} and run it once.\n"
                         "3️⃣ Steam → «Go Offline» and play offline as long as you like.\n\n"
                         "⚠️ Shared account: don't change the password, email or settings.\n📋 Data again — !offline"),
        "off_creds": "💿 {game}\nLogin: {login}\nPassword: {password}\nSteam Guard code — !code {login}",
        "off_none": "🔎 No offline games found. If you've just paid, wait a minute and try again.",
        "help": ("📋 Commands:\n!code — Steam Guard code (several accounts: !code login)\n!time — time left\n"
                 "!data — login and password again\n!extend — extend this account\n!offline — lifetime offline games\n"
                 "GTA 6 on PS5 — send the 6-digit code from the PS5 sign-in screen or the QR-code link"),
        "psn_prompt": ("🎮 GTA 6 on PS5 — order accepted!\n\n"
                       "On the console: Add User > Play as a Guest > Sign In Another Way.\n"
                       "Send the 6-digit code from the PS5 screen or the QR-code link here. Keep the sign-in screen open "
                       "until sign-in is confirmed.\n\n⏳ I'll wait {wait} min for the code. The {hours} h term starts "
                       "after sign-in.\n⚠️ Never send the password of your own PSN account.\n\n💾 {saves}"),
        "psn_checking": "🔐 Code received — confirming sign-in on the PS5, usually about a minute. Keep the sign-in screen open.",
        "psn_bad_code": "⚠️ Code rejected: {why}\nRefresh the code on the PS5 screen and send a new one — 6 digits or the QR-code link.",
        "psn_busy": "⚠️ Can't check the code right now. Send it again in a minute.",
        "psn_retry": "⚠️ Sign-in wasn't confirmed. Refresh the code on the PS5 screen and send a new code or QR-code link.",
        "psn_active": "✅ Sign-in confirmed — GTA 6 is ready to play!\n🕒 Rental until {expires} (MSK). Time left — !time",
        "psn_warn": "⏳ Your GTA 6 PS5 rental ends in {left}. Then the account will be signed out of the console.",
        "psn_ended": "🏁 Your GTA 6 PS5 rental has ended — the account will be signed out of the console. Thank you! 💚",
        "psn_refunded": "⌛ The sign-in time ran out — the GTA 6 rental was cancelled. The seller will refund the order.",
        "psn_time": "⌛ GTA 6 (PS5): {left} left — until {expires} (MSK)",
        "psn_wait": "🎮 GTA 6 (PS5): waiting for the sign-in code — 6 digits from the PS5 screen or the QR-code link.",
    },
}

COMMANDS = {  # команда → (действие, язык ответа)
    "!код": ("code", "ru"), "!code": ("code", "en"), "!guard": ("code", "en"),
    "!время": ("time", "ru"), "!time": ("time", "en"),
    "!данные": ("creds", "ru"), "!data": ("creds", "en"), "!аккаунт": ("creds", "ru"),
    "!продлить": ("extend", "ru"), "!продление": ("extend", "ru"), "!extend": ("extend", "en"),
    "!офлайн": ("offline", "ru"), "!оффлайн": ("offline", "ru"), "!offline": ("offline", "en"),
    "!помощь": ("help", "ru"), "!команды": ("help", "ru"), "!help": ("help", "en"),
}

HUMAN = {
    "bad_key": "неверный API-ключ MUVSell", "no_key": "API-ключ MUVSell не задан",
    "balance": "недостаточно средств на балансе MUVSell", "no_stock": "на MUVSell нет свободных аккаунтов",
    "not_found": "игра или аренда не найдена на MUVSell", "forbidden": "ключ MUVSell не привязан к аккаунту или аккаунт заблокирован",
    "bad_request": "MUVSell отклонил запрос", "wait": "слишком часто — MUVSell просит подождать",
    "net": "MUVSell не отвечает (сеть)", "no_account": "аренда создана, но аккаунт не выдан — выдайте вручную с сайта",
    "term_limit": "срок аренды GTA 6 больше 720 ч — уменьшите срок или количество",
    "http_503": "аренда PS5 временно недоступна (нет подключения к PSN)",
}
ERRORS = {400: "bad_request", 401: "bad_key", 402: "balance", 403: "forbidden", 404: "not_found", 409: "no_stock", 429: "wait"}


class NetError(Exception):
    """Запрос не дошёл или ответ потерян."""


# ============================================================== хост: всё, что зависит от площадки запуска

class Host:
    """Что ядру нужно от окружения. Свой бот для GGSEL — унаследуйте и переопределите методы."""

    def gg(self, method, path, params=None, body=None, version="v1"):
        """Запрос к GGSEL Seller API от имени магазина → разобранный JSON. Путь — от .../api_sellers/api (v1) или /v2."""
        raise NotImplementedError

    def http(self, method, url, headers=None, body=None, timeout=20):
        """Внешний запрос → (HTTP-код, JSON или {}). Сеть/таймаут → NetError."""
        raise NotImplementedError

    def fetch(self, url):
        """Скачать файл (обложку игры) → bytes. Сеть/таймаут/не 200 → NetError."""
        raise NotImplementedError

    def send(self, chat_id, text):
        """Сообщение покупателю в чат заказа GGSEL (chat_id = номер заказа)."""
        self.gg("POST", "/debates/v2", params={"id_i": int(chat_id)}, body={"message": text})

    def load(self):
        raise NotImplementedError

    def save(self, state):
        raise NotImplementedError

    def settings(self):
        return dict(DEFAULTS)

    def log(self, text, level="info"):
        print(f"[{datetime.now(MSK):%H:%M:%S}] {level.upper()}: {text}", flush=True)

    def notify(self, title, body=""):
        self.log(f"{title} {body}".strip(), "warning")

    lock = threading.RLock()


# ============================================================== MUVSell API

class Muv:
    def __init__(self, host, key):
        self.host, self.key, self.error = host, key, ""

    def call(self, method, path, body=None):
        """(ответ, None) или (None, код ошибки). Повтор только для GET и POST с requestId — без двойных списаний."""
        safe = method == "GET" or bool(isinstance(body, dict) and body.get("requestId"))
        headers = {"X-API-Key": self.key, "Accept": "application/json", "User-Agent": f"MUVSellRentGGSEL/{VERSION}"}
        for attempt in range(3):
            for base in (SITE, MIRROR):
                try:
                    code, data = self.host.http(method, base + API_BASE + path, headers, body, timeout=25)
                    break
                except NetError as e:
                    self.error = str(e)[-200:]
                    if not safe:
                        return None, "net"
            else:
                time.sleep(2)
                continue
            if 200 <= code < 300:
                self.error = ""
                return data, None
            self.error = str((data.get("error") if isinstance(data, dict) else "") or f"HTTP {code}")[:200]
            if code == 429 and attempt < 2 and not re.search(r"через|уже|не больше", self.error, re.I):
                time.sleep(5)
                continue
            if code >= 500 and safe and attempt < 2:
                time.sleep(2)
                continue
            return None, ERRORS.get(code, f"http_{code}")
        return None, "net"

    def human(self, err):
        base = HUMAN.get(err, err or "ошибка")
        detail = self.error.strip().rstrip(".")
        return f"{base} ({detail})" if detail and detail not in base else base

    def products(self):
        data, err = self.call("GET", "/rental/products")
        return (data.get("products") or [] if data else None), err

    def offline_catalog(self):
        data, err = self.call("GET", "/offline/catalog")
        return (data.get("games") or [] if data else None), err

    def balance(self):
        return self.call("GET", "/account/balance")

    def cost(self, game_id, hours):
        data, _ = self.call("POST", "/rental/quote", {"gameId": game_id, "durationKey": f"{hours}h", "qty": 1})
        return float(data["totalRub"]) if data and data.get("totalRub") is not None else None

    def paid(self, path, body, pay):
        """«Авто»: рубли кончились — та же оплата долларами (отказ 402 ничего не списал)."""
        data, err = self.call("POST", path, body)
        if err == "balance" and pay == "auto":
            first = self.error.strip().rstrip(".")
            data, err = self.call("POST", path, {**body, "payWith": "usd" if body["payWith"] == "rub" else "rub"})
            if err == "balance":
                self.error = f"{first}; {self.error}"
        return data, err

    def rent(self, game_id, hours, request_id, pay, comment=""):
        return self.paid("/rental/create", {"items": [{"gameId": game_id, "durationKey": f"{hours}h", "qty": 1}],
                                            "payWith": "rub" if pay == "auto" else pay, "comment": comment,
                                            "requestId": request_id}, pay)

    def extend(self, rental_id, hours, request_id, pay):
        return self.paid(f"/rental/{rental_id}/extend", {"durationKey": f"{hours}h", "requestId": request_id,
                                                         "payWith": "rub" if pay == "auto" else pay}, pay)

    def rental(self, rental_id):
        return self.call("GET", f"/rental/{rental_id}")

    def codes(self, rental_id):
        return self.call("GET", f"/rental/{rental_id}/code")

    def terminate(self, rental_id):
        return self.call("POST", f"/rental/{rental_id}/terminate", {})

    def offline_buy(self, game_id, buyer_ref, request_id, pay, only_new=False):
        return self.paid("/offline/buy", {"gameId": game_id, "buyerRef": buyer_ref, "requestId": request_id,
                                          "payWith": "rub" if pay == "auto" else pay, "onlyNew": only_new}, pay)

    def offline_code(self, purchase_id):
        return self.call("GET", f"/offline/purchases/{purchase_id}/code")

    # GTA 6 на PS5: покупка, код входа с экрана консоли, статусы заказов
    def psn_info(self):
        return self.call("GET", "/psn")

    def psn_cost(self, hours):
        data, _ = self.call("POST", "/psn/quote", {"term": f"{int(hours)}h"})
        return float(data["priceRub"]) if data and data.get("priceRub") is not None else None

    def psn_rent(self, hours, request_id, pay):
        return self.paid("/psn/buy", {"term": f"{int(hours)}h", "requestId": request_id,
                                      "payWith": "rub" if pay == "auto" else pay}, pay)

    def psn_orders(self):
        data, err = self.call("GET", "/psn/orders")
        return (data.get("orders") or [] if data else None), err

    def psn_code(self, order_id, code):
        return self.call("POST", f"/psn/orders/{order_id}/code", {"code": code})

    def catalog(self):
        """Игры аренды MUVSell и в конце GTA 6 (PS5) — если ключ видит аренду PS5."""
        prods, err = self.products()
        if prods is None:
            return None, err
        info, _ = self.psn_info()
        if info and info.get("terms"):
            prods = list(prods) + [_gta_product(info)]
        return prods, err


# ============================================================== помощники

def _now():
    return time.time()


def _ts(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _msk(ts):
    return datetime.fromtimestamp(ts, MSK).strftime("%d.%m %H:%M")


def _left(sec, lang="ru"):
    sec = max(0, int(sec))
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    u = ("д", "ч", "мин") if lang == "ru" else ("d", "h", "min")
    parts = ([f"{d} {u[0]}"] if d else []) + ([f"{h} {u[1]}"] if h else []) + ([f"{m} {u[2]}"] if m and not d else [])
    return " ".join(parts) or f"1 {u[2]}"


def _hours_of(text):
    """«3 часа», «1 день», «24h», «2 сут.» → часы. Без единицы («Вариант 2») — None: это не срок."""
    s = str(text or "").lower().replace(",", ".")
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*([a-zа-яё]+)", s):
        n, unit = float(m.group(1)), m.group(2)
        if re.match(r"(д|сут|day|d$)", unit):
            hours = n * 24
        elif re.match(r"(ч|час|h$|hr|hour)", unit):
            hours = n
        else:
            continue
        return int(round(hours)) if 1 <= hours <= 24 * 60 else None
    return None


def _buyer_ref(email, invoice):
    """Метка покупателя для MUVSell: хэш почты — саму почту (ПДн) не передаём."""
    src = (email or "").strip().lower() or f"inv:{invoice}"
    return "gg:" + hashlib.sha256(src.encode()).hexdigest()[:24]


def _first_account(rental):
    for item in (rental or {}).get("items") or []:
        for a in item.get("accounts") or []:
            if a.get("login"):
                return item, a
    return None, None


def _gta_product(info):
    """GET /psn → «игра» GTA 6 (PS5) в списке аренды: сроки и цены PS5, свободные консоли."""
    terms = [t for t in info.get("terms") or [] if t.get("hours")]
    lim = info.get("limits") or {}
    return {"id": GTA_GAME_ID, "name": GTA_NAME, "psn": True, "image": SITE + "/img/gta6.jpg", "description": GTA_ABOUT,
            "available": bool(info.get("available")), "inStock": int(info.get("availableCount") or 0),
            "pricePerHourRub": next((t.get("priceRub") for t in terms if int(t["hours"]) == 1), None),
            "minHours": int(lim.get("minHours") or 1), "maxHours": int(lim.get("maxHours") or PSN_MAX_HOURS),
            "prices": [{"hours": int(t["hours"]), "priceRub": t.get("priceRub")} for t in terms]}


def _psn_code_like(text):
    """6–8 цифр с экрана входа PS5 или ссылка из её QR-кода."""
    s = str(text or "").strip()
    return bool(re.fullmatch(r"\d{6,8}", re.sub(r"[\s-]", "", s)) and len(s) <= 12
                or re.match(r"https?://id\.sonyentertainmentnetwork\.com/id/PSsignin", s, re.I))


def _norm(text):
    return re.sub(r"[^0-9a-zа-я]+", "", str(text or "").lower().replace("ё", "е"))


def _about(game, lang):
    """Описание игры с MUVSell — только в русский текст (оно русское), без ссылок, до 900 символов."""
    text = re.sub(r"https?://\S+|www\.\S+", "", str(game.get("description") or "")).strip()
    if lang != "ru" or not text:
        return ""
    return (text[:900].rsplit(" ", 1)[0] + "…" if len(text) > 900 else text) + "\n\n"


def _image_kind(raw):
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return "jpeg" if raw[:3] == b"\xff\xd8\xff" else None


def _list(data, *keys):
    """Ответы GGSEL бывают списком или словарём со списком внутри."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
    return []


# ============================================================== ядро

class Core:
    def __init__(self, host):
        self.host = host

    # ---------- состояние
    def _st(self):
        st = self.host.load() or {}
        for k, v in (("bindings", {}), ("rentals", []), ("offline", []), ("done", []), ("pending", {}),
                     ("issuing", {}), ("ext_wait", {}), ("paused", []), ("chat_ref", {}), ("t", {}), ("stats", {}),
                     ("psn", [])):
            st.setdefault(k, v)
        return st

    def _save(self, st):
        st["rentals"] = [r for r in st["rentals"] if not r.get("ended") or _now() - r.get("exp", 0) < 7 * 86400][-1500:]
        st["offline"] = st["offline"][-1500:]
        st["psn"] = [r for r in st["psn"] if r.get("status") in PSN_LIVE or _now() - r.get("at", 0) < 14 * 86400][-500:]
        st["done"] = st["done"][-3000:]
        st["chat_ref"] = dict(list(st["chat_ref"].items())[-3000:])
        self.host.save(st)

    def cfg(self):
        return {**DEFAULTS, **{k: v for k, v in (self.host.settings() or {}).items() if v is not None}}

    def api(self):
        key = str(self.cfg().get("muvsell_key") or "").strip()
        return Muv(self.host, key) if key else None

    def _send(self, chat, text):
        try:
            self.host.send(chat, text)
            return True
        except Exception as e:
            self.host.log(f"сообщение в заказ {chat} не ушло: {e}", "error")
            return False

    def _t(self, key, lang, **kw):
        return TEXTS.get(lang, TEXTS["ru"])[key].format(**kw)

    # ---------- привязки
    def bind(self, offer_id, kind, game_id, game, hours=0, title=""):
        if str(game_id) == GTA_GAME_ID:
            kind = "psn"
        with self.host.lock:
            st = self._st()
            st["bindings"][str(offer_id)] = {"offer_id": str(offer_id), "kind": kind, "game_id": str(game_id),
                                             "game": game, "hours": int(hours or 0), "title": title, "enabled": True,
                                             "markup": None, "auto_price": False}
            self._save(st)

    def unbind(self, offer_id):
        with self.host.lock:
            st = self._st()
            gone = st["bindings"].pop(str(offer_id), None)
            self._save(st)
        return gone

    def update_binding(self, offer_id, **fields):
        with self.host.lock:
            st = self._st()
            b = st["bindings"].get(str(offer_id))
            if b:
                b.update(fields)
                self._save(st)
            return b

    # ---------- заказ
    def on_order(self, invoice, chat_id=None):
        """Новый заказ GGSEL. Повтор безопасен: выданные заказы помнятся, а MUVSell узнаёт requestId gg-<заказ>."""
        invoice = str(invoice)
        cfg = self.cfg()
        if not cfg.get("enabled"):
            return
        with self.host.lock:
            st = self._st()
            if invoice in st["done"] or invoice in st["issuing"]:
                return
            st["issuing"][invoice] = _now()
            self._save(st)
        try:
            self._order(invoice, chat_id, cfg)
        except Exception as e:
            self.host.log(f"заказ {invoice}: {e!r}", "error")
            self.host.notify(f"⚠️ Заказ #{invoice}: ошибка автовыдачи", str(e)[:300])
        finally:
            with self.host.lock:
                st = self._st()
                st["issuing"].pop(invoice, None)
                self._save(st)

    def _info(self, invoice):
        data = self.host.gg("GET", f"/purchase/info/{invoice}")
        return (data or {}).get("content") or {}

    def _order(self, invoice, chat_id, cfg):
        info = self._info(invoice)
        st = self._st()
        b = st["bindings"].get(str(info.get("item_id")))
        if not b or not b.get("enabled"):
            return self._mark(invoice)  # не наш оффер
        state = int(info.get("invoice_state") or 0)
        if state in (2, 5):  # отменён или возврат
            return self._mark(invoice)
        if state not in (3, 4):  # ещё не оплачен — проверим позже
            with self.host.lock:
                st = self._st()
                st["pending"].setdefault(invoice, _now())
                self._save(st)
            return
        chat = str(chat_id or invoice)
        email = ((info.get("buyer_info") or {}).get("email") or "")
        ref = _buyer_ref(email, invoice)
        lang = "en" if str(info.get("lang") or "").lower().startswith("en") else "ru"
        qty = max(1, int(float(info.get("cnt_goods") or 1)))
        with self.host.lock:
            st = self._st()
            st["chat_ref"][chat] = ref
            st["pending"].pop(invoice, None)
            self._save(st)
        api = self.api()
        if not api:
            return self._fail(invoice, chat, lang, b, "no_key", None)
        if b["kind"] == "offline":
            return self._offline(invoice, chat, lang, b, ref, qty, api, cfg)
        # срок из опции — только из вариантов, заданных продавцом (у них есть user_data_id); свободный текст
        # покупателя («720 ч» в текстовом поле) не читаем: иначе он сам назначит себе срок за цену одного часа
        per = next((h for h in (_hours_of(o.get("user_data")) for o in info.get("options") or []
                                if o.get("user_data_id")) if h and h <= 720), None) or int(b.get("hours") or 1)
        hours = per * qty
        if b["kind"] == "psn":
            return self._psn(invoice, chat, lang, b, hours, api, cfg)
        ext = self._ext_target(st, ref, b["game_id"], cfg)
        if ext:
            return self._extend(invoice, chat, lang, b, ext, hours, api, cfg)
        self.host.log(f"заказ {invoice}: {b['game']} на {hours} ч")
        data, err = api.rent(b["game_id"], hours, f"gg-{invoice}", cfg.get("pay") or "auto", comment=f"GGSEL #{invoice}")
        if not data:
            return self._fail(invoice, chat, lang, b, err, api)
        rental = data.get("rental") or {}
        item, acc = _first_account(rental)
        if not acc:
            return self._fail(invoice, chat, lang, b, "no_account", api)
        exp = _ts(item.get("endsAt") or rental.get("endsAt")) or _now() + hours * 3600
        rec = {"order": invoice, "rental_id": rental.get("id"), "game_id": b["game_id"], "game": b["game"],
               "offer_id": b["offer_id"], "login": acc["login"], "password": acc.get("password", ""), "chat": chat,
               "ref": ref, "lang": lang, "hours": hours, "exp": exp, "warned": False, "ended": False,
               "guard": bool(acc.get("hasGuard", True)), "at": _now()}
        sent = self._send(chat, self._t("delivery", lang, game=b["game"], login=acc["login"],
                                        password=acc.get("password", ""), hours=hours, expires=_msk(exp),
                                        ext=int(cfg.get("ext_minutes") or 30)))
        with self.host.lock:
            st = self._st()
            st["rentals"] = [r for r in st["rentals"] if r.get("order") != invoice] + [rec]
            day = datetime.now(MSK).strftime("%Y-%m-%d")
            st["stats"][day] = st["stats"].get(day, 0) + 1
            st["stats"] = dict(sorted(st["stats"].items())[-60:])
            self._save(st)
        self._mark(invoice)
        if not sent:
            self.host.notify(f"⚠️ Заказ #{invoice}: аренда взята, но сообщение покупателю не ушло",
                             f"{b['game']}: логин {acc['login']} — отправьте данные вручную.")
        elif cfg.get("notify_sales"):
            self.host.notify(f"✅ Заказ #{invoice}: выдана аренда {b['game']}", f"{hours} ч, логин {acc['login']}")

    def _psn(self, invoice, chat, lang, b, hours, api, cfg):
        """GTA 6 на PS5: аренда на MUVSell, затем покупатель присылает в чат код с экрана входа PS5."""
        if hours > PSN_MAX_HOURS:
            return self._fail(invoice, chat, lang, b, "term_limit", api)
        self.host.log(f"заказ {invoice}: GTA 6 (PS5) на {hours} ч")
        data, err = api.psn_rent(hours, f"gg-{invoice}", cfg.get("pay") or "auto")
        if not data:
            return self._fail(invoice, chat, lang, b, err, api)
        o = data.get("order") or {}
        if not o.get("id"):
            return self._fail(invoice, chat, lang, b, "no_account", api)
        rec = {"order": invoice, "psn_id": o["id"], "chat": chat, "lang": lang, "game": b["game"],
               "offer_id": b["offer_id"], "hours": int(o.get("hours") or hours), "status": o.get("status") or "await_code",
               "exp": _ts(o.get("endsAt")), "error": o.get("error"), "warned": False, "at": _now()}
        with self.host.lock:
            st = self._st()
            st["psn"] = [r for r in st["psn"] if r.get("order") != invoice] + [rec]
            day = datetime.now(MSK).strftime("%Y-%m-%d")
            st["stats"][day] = st["stats"].get(day, 0) + 1
            st["stats"] = dict(sorted(st["stats"].items())[-60:])
            self._save(st)
        self._mark(invoice)
        left = _ts(o.get("codeDeadline")) - _now()
        wait = max(1, int(left // 60)) if left > 0 else 60
        if rec["status"] == "active":
            text = self._t("psn_active", lang, expires=_msk(rec["exp"]))
        elif rec["status"] == "approving":
            text = self._t("psn_checking", lang)
        else:
            text = self._t("psn_prompt", lang, wait=wait, hours=rec["hours"], saves=GTA_SAVES[lang == "en"])
        if not self._send(chat, text):
            self.host.notify(f"⚠️ Заказ #{invoice}: аренда GTA 6 взята, но сообщение покупателю не ушло",
                             "Напишите в чат заказа: на PS5 «Добавить пользователя» → «Играть как гость» → «Войти другим "
                             "способом» и пришлите 6 цифр с экрана.")
        elif cfg.get("notify_sales"):
            self.host.notify(f"🎮 Заказ #{invoice}: GTA 6 на PS5, {rec['hours']} ч", "Жду код входа от покупателя.")

    def _psn_code(self, chat, text):
        """Покупатель прислал код/QR-ссылку: отдаём его заказу GTA 6 этого чата, который ждёт код."""
        st = self._st()
        rec = next((r for r in reversed(st["psn"]) if r.get("chat") == chat and r.get("status") == "await_code"), None)
        if not rec:
            return False
        lang = rec.get("lang", "ru")
        api = self.api()
        if not api:
            self._send(chat, self._t("psn_busy", lang))
            return True
        data, err = api.psn_code(rec["psn_id"], str(text).strip())
        if err:
            if err == "net":
                self._send(chat, self._t("psn_busy", lang))
            else:
                self._send(chat, self._t("psn_bad_code", lang, why=(api.error or api.human(err)).rstrip(".")))
            return True
        o = (data or {}).get("order") or {}
        self._psn_patch(rec, status=o.get("status") or "approving", error=None)
        self._send(chat, self._t("psn_checking", lang))
        return True

    def _psn_patch(self, rec, **fields):
        with self.host.lock:
            st = self._st()
            for r in st["psn"]:
                if r.get("psn_id") == rec.get("psn_id"):
                    r.update(fields)
            self._save(st)

    def _psn_tick(self, cfg):
        """Статусы заказов GTA 6: вход подтверждён, код не подошёл, нет кода (возврат), напоминание, конец."""
        live = [r for r in self._st()["psn"] if r.get("status") in PSN_LIVE]
        api = self.api() if live else None
        if not api:
            return
        orders, _ = api.psn_orders()
        if orders is None:
            return
        by = {str(o.get("id")): o for o in orders}
        warn = int(cfg.get("warn_minutes") or 0) * 60
        for r in live:
            o = by.get(str(r.get("psn_id")))
            lang = r.get("lang", "ru")
            if not o:
                if r.get("exp") and _now() > r["exp"] + 86400:  # выпал из списка MUVSell давно после конца
                    self._psn_patch(r, status="done")
                continue
            status, prev = o.get("status") or r["status"], r["status"]
            fields = {"status": status, "exp": _ts(o.get("endsAt")) or r.get("exp") or 0}
            if status == "await_code" and o.get("error") and o.get("error") != r.get("error"):
                fields["error"] = o.get("error")
                self._send(r["chat"], self._t("psn_retry", lang))
            elif status == "active" and prev != "active":
                self._send(r["chat"], self._t("psn_active", lang, expires=_msk(fields["exp"])))
                if cfg.get("notify_sales"):
                    self.host.notify(f"✅ Заказ #{r['order']}: GTA 6 запущена на PS5", f"до {_msk(fields['exp'])} (МСК)")
            elif status == "active" and warn and not r.get("warned") and 0 < fields["exp"] - _now() <= warn:
                fields["warned"] = True
                self._send(r["chat"], self._t("psn_warn", lang, left=_left(fields["exp"] - _now(), lang)))
            elif status == "refunded":
                self._send(r["chat"], self._t("psn_refunded", lang))
                self.host.notify(f"↩️ Заказ #{r['order']}: покупатель не прислал код PS5 — MUVSell вернул деньги",
                                 "Оформите возврат покупателю в кабинете площадки.")
            elif status in ("ending", "done") and prev not in ("ending", "done"):
                self._send(r["chat"], self._t("psn_ended", lang))
            if any(r.get(k) != v for k, v in fields.items()):
                self._psn_patch(r, **fields)

    def _ext_target(self, st, ref, game_id, cfg):
        """Покупатель написал !продлить и купил ту же игру в течение ext_minutes — продлеваем его аренду."""
        w = st["ext_wait"].get(ref)
        if not w or w.get("game_id") != game_id or _now() - w.get("at", 0) > int(cfg.get("ext_minutes") or 30) * 60:
            return None
        return next((r for r in st["rentals"] if r.get("rental_id") == w.get("rental_id") and not r.get("ended")
                     and r["exp"] > _now()), None)

    def _extend(self, invoice, chat, lang, b, rec, hours, api, cfg):
        data, err = api.extend(rec["rental_id"], hours, f"gg-{invoice}-ext", cfg.get("pay") or "auto")
        if not data:
            return self._fail(invoice, chat, lang, b, err, api)
        exp = _ts(data.get("endsAt") or (data.get("rental") or {}).get("endsAt")) or rec["exp"] + hours * 3600
        with self.host.lock:
            st = self._st()
            for r in st["rentals"]:
                if r.get("rental_id") == rec["rental_id"]:
                    r.update(exp=exp, warned=False, hours=r.get("hours", 0) + hours)
            st["ext_wait"].pop(rec["ref"], None)
            self._save(st)
        self._mark(invoice)
        self._send(chat, self._t("extended", lang, game=rec["game"], hours=hours, login=rec["login"], expires=_msk(exp)))
        if chat != rec["chat"]:
            self._send(rec["chat"], self._t("extended", lang, game=rec["game"], hours=hours, login=rec["login"],
                                            expires=_msk(exp)))
        if cfg.get("notify_sales"):
            self.host.notify(f"🔄 Заказ #{invoice}: продлена аренда {rec['game']}", f"+{hours} ч, логин {rec['login']}")

    def _offline(self, invoice, chat, lang, b, ref, qty, api, cfg):
        n_max = min(qty, OFF_MAX_QTY)
        got = []
        for n in range(1, n_max + 1):
            data, err = api.offline_buy(b["game_id"], ref, f"gg-{invoice}-off-{n}", cfg.get("pay") or "auto",
                                        only_new=n > 1)
            if not data:
                if not got:
                    return self._fail(invoice, chat, lang, b, err, api)
                break
            p = data.get("purchase") or {}
            got.append(p)
            self._send(chat, self._t("off_delivery", lang, game=b["game"], login=p.get("login", ""),
                                     password=p.get("password", "")))
        with self.host.lock:
            st = self._st()
            for p in got:
                st["offline"].append({"order": invoice, "id": p.get("id"), "game": b["game"], "login": p.get("login"),
                                      "password": p.get("password"), "guard": bool(p.get("guard")), "chat": chat,
                                      "ref": ref, "at": _now()})
            self._save(st)
        self._mark(invoice)
        if len(got) < qty:
            self.host.notify(f"⚠️ Заказ #{invoice}: выдано {len(got)} из {qty} шт. {b['game']}",
                             "Остальное выдайте вручную или оформите частичный возврат в кабинете GGSEL.")
        elif cfg.get("notify_sales"):
            self.host.notify(f"✅ Заказ #{invoice}: оффлайн-игра {b['game']}", f"{len(got)} шт.")

    def _fail(self, invoice, chat, lang, b, err, api):
        self._mark(invoice)
        self._send(chat, self._t("problem", lang))
        why = api.human(err) if api else HUMAN.get(err, err)
        self.host.notify(f"⚠️ Заказ #{invoice} ({b.get('game')}) не выдан автоматически",
                         f"Причина: {str(why).rstrip('.')}. Выдайте вручную или оформите возврат в кабинете GGSEL.")

    def _mark(self, invoice):
        with self.host.lock:
            st = self._st()
            if invoice not in st["done"]:
                st["done"].append(invoice)
            st["pending"].pop(invoice, None)
            self._save(st)

    # ---------- чат
    def on_message(self, chat_id, text):
        """Сообщение покупателя в чате заказа. Ответ — на команды с «!» и на код входа PS5 (заказ GTA 6 ждёт его),
        остальное не трогаем."""
        if _psn_code_like(text):
            return self._psn_code(str(chat_id), text)
        words = str(text or "").strip().split()
        if not words or not words[0].startswith("!"):
            return
        cmd = COMMANDS.get(words[0].lower())
        if not cmd:
            return
        action, lang = cmd
        arg = words[1].strip().lower() if len(words) > 1 else ""
        chat = str(chat_id)
        st = self._st()
        # Только записи ЭТОГО чата: почту на GGSEL покупатель вводит сам, по ней нельзя отдавать чужие пароли.
        # Метка по почте нужна лишь чтобы связать !продлить с повторной покупкой (_ext_target).
        mine = [r for r in st["rentals"] if not r.get("ended") and r["exp"] > _now() and r["chat"] == chat]
        offs = [p for p in st["offline"] if p["chat"] == chat]
        if action == "help":
            return self._send(chat, self._t("help", lang))
        if action == "offline":
            if not offs:
                return self._send(chat, self._t("off_none", lang))
            return self._send(chat, "\n\n".join(self._t("off_creds", lang, game=p["game"], login=p["login"],
                                                        password=p["password"]) for p in offs[-5:]))
        if action == "code":
            return self._code(chat, lang, arg, mine, offs)
        ps = [r for r in st["psn"] if r.get("chat") == chat and r.get("status") in ("await_code", "approving", "active")]
        if action == "time" and ps:
            lines = [self._t("psn_time", lang, left=_left(r["exp"] - _now(), lang), expires=_msk(r["exp"]))
                     if r["status"] == "active" and r.get("exp") else self._t("psn_checking", lang)
                     if r["status"] == "approving" else self._t("psn_wait", lang) for r in ps]
            lines += [self._t("time_left", lang, game=r["game"], login=r["login"], left=_left(r["exp"] - _now(), lang),
                              expires=_msk(r["exp"])) for r in mine]
            return self._send(chat, "\n".join(lines))
        if not mine:
            return self._send(chat, self._t("no_rental", lang))
        if arg:
            mine = [r for r in mine if r["login"].lower() == arg] or mine
        if action == "time":
            return self._send(chat, "\n".join(self._t("time_left", lang, game=r["game"], login=r["login"],
                                                      left=_left(r["exp"] - _now(), lang), expires=_msk(r["exp"]))
                                              for r in mine))
        if action == "creds":
            return self._send(chat, "\n\n".join(self._t("creds", lang, game=r["game"], login=r["login"],
                                                        password=r["password"], expires=_msk(r["exp"])) for r in mine))
        if action == "extend":
            r = next((x for x in mine if x["chat"] == chat), mine[-1])
            with self.host.lock:
                st = self._st()
                st["ext_wait"][r["ref"]] = {"rental_id": r["rental_id"], "game_id": r["game_id"], "at": _now()}
                st["ext_wait"] = {k: v for k, v in st["ext_wait"].items() if _now() - v["at"] < 6 * 3600}
                self._save(st)
            return self._send(chat, self._t("ext_wait", lang, ext=int(self.cfg().get("ext_minutes") or 30),
                                            login=r["login"]))

    def _ref_of(self, chat):
        st = self._st()
        if chat in st["chat_ref"]:
            return st["chat_ref"][chat]
        try:
            info = self._info(chat)
        except Exception:
            return ""
        ref = _buyer_ref((info.get("buyer_info") or {}).get("email"), chat) if info else ""
        if ref:
            with self.host.lock:
                st = self._st()
                st["chat_ref"][chat] = ref
                self._save(st)
        return ref

    def _code(self, chat, lang, arg, mine, offs, again=True):
        api = self.api()
        targets = [("rent", r) for r in mine] + [("off", p) for p in offs]
        if arg:
            targets = [t for t in targets if t[1]["login"].lower() == arg]
        if not targets:
            return self._send(chat, self._t("no_rental", lang))
        if len(targets) > 1:
            here = [t for t in targets if t[1]["chat"] == chat]
            if len(here) == 1:
                targets = here
            else:
                return self._send(chat, self._t("code_which", lang, logins="\n".join(
                    f"• {t[1]['login']}" for t in targets)))
        kind, x = targets[0]
        if not api:
            return self._send(chat, self._t("code_fail", lang))
        if kind == "rent":
            data, err = api.codes(x["rental_id"])
            codes = (data or {}).get("codes") or []
            c = next((c for c in codes if c.get("login", "").lower() == x["login"].lower()), codes[0] if codes else None)
            if data is not None and not codes:
                return self._send(chat, self._t("no_guard", lang, login=x["login"]))
        else:
            data, err = api.offline_code(x["id"])
            c = data if data and data.get("code") else None
            if err == "no_stock" and re.search(r"нет Steam Guard", api.error or ""):
                return self._send(chat, self._t("no_guard", lang, login=x["login"]))
        if c and again and int(c.get("expiresIn") or 30) < 5:  # код вот-вот сменится — ждём свежий (один раз)
            time.sleep(int(c["expiresIn"]) + 1)
            return self._code(chat, lang, x["login"].lower(), mine, offs, again=False)
        if c and c.get("code"):
            return self._send(chat, self._t("code", lang, login=x["login"], code=c["code"], ttl=c.get("expiresIn", 30)))
        self._send(chat, self._t("code_fail", lang))
        self.host.notify(f"⚠️ Не удалось получить код Steam Guard для {x['login']}", api.human(err))

    # ---------- фон
    def tick(self):
        """Раз в ~30 с: неоплаченные заказы, предупреждения и окончания аренд, возвраты, наличие и цены."""
        cfg = self.cfg()
        st = self._st()
        for invoice, at in list(st["pending"].items()):
            if _now() - at > PENDING_MAX_SEC:
                with self.host.lock:
                    s2 = self._st()
                    s2["pending"].pop(invoice, None)
                    self._save(s2)
                continue
            if cfg.get("enabled") and _now() - st["t"].get(f"p:{invoice}", 0) > 60:
                self._stamp(f"p:{invoice}")
                with self.host.lock:
                    s2 = self._st()
                    if invoice in s2["done"]:
                        s2["done"].remove(invoice)
                        self._save(s2)
                self.on_order(invoice)
        for inv, at in list(st["issuing"].items()):  # выдача оборвалась (перезапуск) — продолжаем, requestId тот же
            if _now() - at > 600:
                with self.host.lock:
                    s2 = self._st()
                    s2["issuing"].pop(inv, None)
                    self._save(s2)
                self.on_order(inv)
        self._rentals(cfg)
        self._psn_tick(cfg)
        if self._due("refund", REFUND_SEC):
            self._refunds()
        if cfg.get("auto_stock") and self._due("stock", STOCK_SEC):
            self._stock()
        if self._due("price", PRICE_SEC):
            self._prices()

    def _stamp(self, key):
        with self.host.lock:
            st = self._st()
            st["t"][key] = _now()
            st["t"] = dict(list(st["t"].items())[-500:])
            self._save(st)

    def _due(self, key, every):
        if _now() - self._st()["t"].get(key, 0) < every:
            return False
        self._stamp(key)
        return True

    def _rentals(self, cfg):
        warn = int(cfg.get("warn_minutes") or 0) * 60
        api = self.api()
        st = self._st()
        for r in [r for r in st["rentals"] if not r.get("ended")]:
            left = r["exp"] - _now()
            if left <= 0 or (warn and left <= warn and not r.get("warned")):
                # сверяемся с MUVSell: аренду могли продлить с сайта или завершить раньше
                data = api.rental(r["rental_id"])[0] if api and r.get("rental_id") else None
                rent = (data or {}).get("rental") or {}
                exp = _ts(rent.get("endsAt")) or r["exp"]
                active = rent.get("status") == "active" if rent else left > 0
                if active and exp > _now() + 60 and exp > r["exp"] + 60:
                    self._patch(r, exp=exp, warned=False)
                    continue
                if left <= 0 and not active or left <= -600:
                    self._patch(r, ended=True)
                    self._send(r["chat"], self._t("ended", r.get("lang", "ru"), game=r["game"], login=r["login"]))
                elif left > 0 and not r.get("warned"):
                    self._patch(r, warned=True)
                    self._send(r["chat"], self._t("warn", r.get("lang", "ru"), game=r["game"], login=r["login"],
                                                  left=_left(left, r.get("lang", "ru"))))

    def _patch(self, rec, **fields):
        with self.host.lock:
            st = self._st()
            for r in st["rentals"]:
                if r.get("rental_id") == rec.get("rental_id") and r.get("order") == rec.get("order"):
                    r.update(fields)
            self._save(st)

    def _refunds(self):
        """Возврат денег на GGSEL — аренда этого заказа заканчивается сразу."""
        api = self.api()
        st = self._st()
        for r in [r for r in st["rentals"] if not r.get("ended") and r["exp"] > _now()][:30]:
            try:
                state = int(self._info(r["order"]).get("invoice_state") or 0)
            except Exception:
                continue
            if state == 5:
                if api:
                    api.terminate(r["rental_id"])
                self._patch(r, ended=True)
                self._send(r["chat"], self._t("refunded", r.get("lang", "ru"), game=r["game"], login=r["login"]))
                self.host.notify(f"↩️ Заказ #{r['order']}: возврат — аренда {r['game']} завершена", r["login"])

    def _stock(self):
        """Нет свободных аккаунтов игры — офферы аренды на паузу; освободились — включаем то, что выключили мы."""
        api = self.api()
        if not api:
            return
        prods, err = api.catalog()
        if prods is None:
            return
        free = {str(p.get("id")): int(p.get("inStock") or 0) for p in prods}
        st = self._st()
        rent = [b for b in st["bindings"].values() if b.get("enabled") and (b.get("kind") == "rent"
                or b.get("kind") == "psn" and GTA_GAME_ID in free)]
        paused = set(st["paused"])
        stop = [b["offer_id"] for b in rent if free.get(b["game_id"], 0) <= 0 and b["offer_id"] not in paused]
        back = [b["offer_id"] for b in rent if free.get(b["game_id"], 0) > 0 and b["offer_id"] in paused]
        back += [o for o in paused if o not in st["bindings"] or not st["bindings"][o].get("enabled")]  # отвязали — вернуть
        for ids, path, add in ((stop, "/offers/batch_pause", True), (back, "/offers/batch_activate", False)):
            if not ids:
                continue
            try:
                self.host.gg("POST", path, body={"offer_ids": [int(i) for i in ids][:100]}, version="v2")
            except Exception as e:
                self.host.log(f"офферы {ids}: {path} не вышло — {e}", "warning")
                continue
            paused = paused | set(ids) if add else paused - set(ids)
            self.host.log(("пауза (нет аккаунтов): " if add else "снова в продаже: ") + ", ".join(ids))
        with self.host.lock:
            st = self._st()
            st["paused"] = sorted(paused)
            self._save(st)

    def _prices(self):
        """Привязки с «ценой по наценке»: цена оффера = стоимость на MUVSell × (1 + наценка %), вверх до рубля."""
        api = self.api()
        st = self._st()
        todo = [b for b in st["bindings"].values() if b.get("auto_price") and b.get("kind") in ("rent", "psn")
                and b.get("hours")]
        if not api or not todo:
            return
        for b in todo:
            cost = api.psn_cost(int(b["hours"])) if b["kind"] == "psn" else api.cost(b["game_id"], int(b["hours"]))
            if not cost:
                continue
            price = math.ceil(cost * (1 + float(b.get("markup") or 0) / 100))
            if abs(price - float(b.get("price") or 0)) < 1:
                continue
            try:
                self.host.gg("PATCH", f"/offers/{b['offer_id']}", body={"price": price, "currency": "RUB"}, version="v2")
                self.update_binding(b["offer_id"], price=price)
                self.host.log(f"оффер {b['offer_id']}: цена {price} ₽ (MUVSell {cost} ₽ + {b.get('markup') or 0} %)")
            except Exception as e:
                self.host.log(f"оффер {b['offer_id']}: цена не изменена — {e}", "warning")

    # ---------- автовыставление
    def list_games(self, ids):
        """Создать товары GGSEL для игр MUVSell и привязать их. ids — ["rent:<id игры>", "off:<id игры>"].
        Возвращает строки отчёта (их же пишет в журнал и в state["list_log"])."""
        api = self.api()
        if not api:
            return [HUMAN["no_key"]]
        cfg = self.cfg()
        rent, off, err = self.games()
        if err and not rent and not off:
            return ["MUVSell: " + api.human(err)]
        terms = sorted({int(t) for t in cfg.get("list_terms") or [] if str(t).strip().isdigit() and 1 <= int(t) <= 720}) or [1]
        markup = max(0.0, float(cfg.get("list_markup") or 0))
        report = []
        for gid in list(dict.fromkeys(str(i) for i in ids or []))[:LIST_MAX]:
            kind, _, game_id = gid.partition(":")
            g = next((x for x in (rent if kind == "rent" else off) if str(x.get("id")) == game_id), None)
            if kind not in ("rent", "off") or not g:
                report.append(f"{gid}: игры нет на MUVSell")
                continue
            want = "offline" if kind == "off" else "psn" if game_id == GTA_GAME_ID else "rent"
            have = next((b for b in self._st()["bindings"].values() if b.get("listed") and b["game_id"] == game_id
                         and b["kind"] == want), None)
            if have:
                report.append(f"{g['name']}: уже выставлена — товар #{have['offer_id']}")
                continue
            try:
                line = self._list_one(kind, g, terms, markup, cfg, api)
            except Exception as e:
                line = f"{g['name']}: не выставлена — {str(e)[:240]}"
            self.host.log(line)
            report.append(line)
            time.sleep(1)  # не душим API площадки
        with self.host.lock:
            st = self._st()
            stamp = datetime.now(MSK).strftime("%d.%m %H:%M")
            st["list_log"] = [f"{stamp} {x}" for x in reversed(report)] + list(st.get("list_log") or [])
            st["list_log"] = st["list_log"][:60]
            self._save(st)
        return report

    def _cover(self, url):
        """Обложка игры → data:image/…;base64 (GGSEL берёт картинку в base64). Не JPEG/PNG или >5 МБ — None."""
        if not url:
            return None
        try:
            raw = self.host.fetch(url)
        except Exception as e:
            self.host.log(f"обложка {url}: {e}", "warning")
            return None
        kind = _image_kind(raw or b"")
        if not kind or len(raw) > 5 * 1024 * 1024:
            return None
        return f"data:image/{kind};base64," + base64.b64encode(raw).decode()

    def _category(self, name, cfg, alt=()):
        """Конечная категория GGSEL для игры: «…<игра>…Аренда…» → ID из настроек → «…<игра>…Аккаунты…».
        alt — другие названия игры (GTA 6: «Grand Theft Auto VI»…), ищем и по ним."""
        best, best_score = None, 0
        for q in (name, *alt):
            try:
                data = self.host.gg("GET", "/categories/search", params={"q": q[:60], "limit": 50}, version="v2")
            except Exception as e:
                self.host.log(f"поиск категории «{q}»: {e}", "warning")
                data = {}
            key = _norm(q)

            def score(c):
                where = f"{c.get('tree') or ''} {c.get('title') or ''}"
                if c.get("has_children") or not key or key not in _norm(where):
                    return 0
                return 2 if re.search(r"аренд|rent", where, re.I) else 1 if re.search(r"аккаунт|account", where, re.I) else 0

            for c in _list(data, "data"):
                if score(c) > best_score:
                    best, best_score = c, score(c)
            if best_score == 2:
                return int(best["id"]), best.get("tree") or best.get("title")
        own = int(float(cfg.get("list_category") or 0))
        if own > 0:
            return own, f"#{own} из настроек"
        if best:
            return int(best["id"]), best.get("tree") or best.get("title")
        return None, None

    def _term_prices(self, g, terms, markup, api):
        """[(часы, цена ₽ с наценкой)] — только сроки, которые MUVSell продаёт для этой игры."""
        lo, hi = int(g.get("minHours") or 1), int(g.get("maxHours") or 720)
        known = {int(p["hours"]): float(p["priceRub"]) for p in g.get("prices") or []
                 if p.get("hours") and p.get("priceRub") is not None}
        out = []
        for h in terms:
            if not lo <= h <= hi:
                continue
            cost = known.get(h) or (api.psn_cost(h) if g.get("psn") else api.cost(g["id"], h))
            if cost:
                out.append((h, int(math.ceil(cost * (1 + markup / 100)))))
        return out

    def _list_one(self, kind, g, terms, markup, cfg, api):
        name = g["name"]
        cat, where = self._category(*((GTA_ALT[0], cfg, GTA_ALT[1:]) if g.get("psn") else (name, cfg)))
        if not cat:
            return (f"{name}: не выставлена — не нашёл категорию GGSEL. Укажите запасную категорию в настройках "
                    "(«Категория GGSEL, если своя для игры не нашлась»; без Lovsel — list_category)")
        cover = self._cover(g.get("image"))
        if not cover:
            return f"{name}: не выставлена — не скачалась обложка игры"
        rent = kind == "rent"
        prices = self._term_prices(g, terms, markup, api) if rent else []
        if rent and not prices:
            return f"{name}: не выставлена — MUVSell не продаёт её на выбранные сроки"
        base_h, base = prices[0] if rent else (0, int(math.ceil(float(g.get("priceRub") or 0) * (1 + markup / 100))))
        if base <= 0:
            return f"{name}: не выставлена — нет цены на MUVSell"
        p = "psn_" if g.get("psn") else "rent_" if rent else "off_"
        body = {"currency": "RUB", "price": base, "category_id": cat, "cover_image_ru": cover, "cover_image_en": cover,
                "is_autoselling": False, "is_unlimited_quantity": True}
        for i, lang in enumerate(("ru", "en")):
            body[f"title_{lang}"] = LISTING[p + "title"][i].format(game=name)[:100]
            body[f"description_{lang}"] = LISTING[p + "desc"][i].format(game=name, about=_about(g, lang))[:3000]
            body[f"instructions_{lang}"] = LISTING[p + "instr"][i]
        data = self.host.gg("POST", "/offers", body=body, version="v2")
        offer = (data or {}).get("data") or {}
        oid = str(offer.get("id") or "")
        if not oid:
            raise RuntimeError(f"GGSEL не вернул номер товара: {str(data)[:200]}")
        note = ""
        if len(prices) > 1:
            try:
                self._variants(oid, prices)
            except Exception as e:
                note += f"; выбор срока не добавился ({str(e)[:120]}) — продаётся {base_h} ч"
        if offer.get("status") != "active":
            try:
                self.host.gg("POST", "/offers/batch_activate", body={"offer_ids": [int(oid)]}, version="v2")
            except Exception as e:
                note += f"; не включился ({str(e)[:80]}) — включите его в кабинете GGSEL"
        self.bind(oid, "rent" if rent else "offline", g["id"], name, base_h, body["title_ru"])
        self.update_binding(oid, listed=True, terms=[h for h, _ in prices], price=base, markup=markup)
        terms_txt = ", ".join(f"{TERMS.get(h, (f'{h} ч',))[0]} — {pr} ₽" for h, pr in prices) or f"{base} ₽"
        return f"{name}: выставлена — товар #{oid} ({terms_txt}), категория {where}{note}"

    def _variants(self, oid, prices):
        """Опция «Срок аренды»: варианты «1 час», «6 часов», «1 день»… с доплатой к цене самого короткого срока.
        Ядро потом читает срок из названия варианта (у вариантов продавца есть user_data_id)."""
        data = self.host.gg("POST", f"/offers/{oid}/options", body={"options": [{
            "type": "radio_button", "status": "active", "title_ru": "Срок аренды", "title_en": "Rental term",
            "is_required": True, "position": 1}]}, version="v2")
        opt = next((o.get("id") for o in _list(data, "data") if o.get("id")), None)
        if not opt:
            raise RuntimeError(f"опция не создана: {str(data)[:120]}")
        base = prices[0][1]
        self.host.gg("POST", f"/offers/{oid}/options/{opt}/variants", body={"variants": [{
            "title_ru": TERMS.get(h, (f"{h} ч", f"{h} h"))[0], "title_en": TERMS.get(h, (f"{h} ч", f"{h} h"))[1],
            "price": pr - base, "discount_type": "fixed", "impact_type": "increase", "is_default": i == 0,
            "status": "active", "position": i + 1} for i, (h, pr) in enumerate(prices)]}, version="v2")

    # ---------- для интерфейса
    def games(self):
        api = self.api()
        if not api:
            return [], [], "no_key"
        rent, err = api.catalog()
        off, err2 = api.offline_catalog()
        return rent or [], off or [], err or err2


# ============================================================== Lovsel

try:
    from lovsel_sdk import WebPlugin, ui, ValidationError  # noqa: E402
    _SDK = True
except ImportError:  # без Lovsel: ядро и отдельный запуск app не используют
    _SDK = False

    class WebPlugin:
        def __init__(self, manifest):
            self.manifest = manifest

_LOCKS = {}
_THREADS = {}


class LovselHost(Host):
    def __init__(self, ctx):
        self.ctx = ctx
        uid = str(getattr(ctx, "user_id", "") or "x")
        self.lock = _LOCKS.setdefault(uid, threading.RLock())

    def gg(self, method, path, params=None, body=None, version="v1"):
        return self.ctx.ggsel.request(method, path, params=params, json=body, version=version)

    def http(self, method, url, headers=None, body=None, timeout=20):
        try:
            r = self.ctx.http.request(method, url, headers=headers, json=body, timeout=(8, timeout))
        except Exception as e:
            if getattr(e, "response", None) is not None:
                r = e.response
            else:
                raise NetError(str(e))
        try:
            data = r.json()
        except Exception:
            data = {}
        return r.status_code, data

    def fetch(self, url):
        try:
            r = self.ctx.http.request("GET", url, timeout=(8, 30))
        except Exception as e:
            raise NetError(str(e))
        if r.status_code != 200:
            raise NetError(f"HTTP {r.status_code}")
        return r.content

    def send(self, chat_id, text):
        self.ctx.ggsel.send_message(int(chat_id), text)

    def load(self):
        return self.ctx.storage.get("state", {}) or {}

    def save(self, state):
        self.ctx.storage.set("state", state)

    def settings(self):
        return dict(self.ctx.settings or {})

    def log(self, text, level="info"):
        self.ctx.log(str(text), level)

    def notify(self, title, body=""):
        try:
            self.ctx.notify(title, body)
        except Exception:
            self.ctx.log(f"{title} {body}", "warning")


# точку входа проверка при загрузке ищет на верхнем уровне модуля
app = WebPlugin(MANIFEST)

if _SDK:
    app.settings([
        ui.field.text("muvsell_key", "API-ключ MUVSell", secret=True,
                      hint="muvsell.store → Профиль → API. Аренды оплачиваются с баланса этого аккаунта."),
        ui.field.switch("enabled", "Автовыдача включена", default=True),
        ui.field.select("pay", "Чем платить на MUVSell", [("auto", "Сначала рубли, потом доллары"),
                                                          ("rub", "Только рубли"), ("usd", "Только доллары")],
                        default="auto"),
        ui.field.switch("auto_stock", "Пауза офферов, когда на MUVSell нет свободных аккаунтов", default=True),
        ui.field.number("warn_minutes", "Предупреждать покупателя до конца аренды", min=0, max=120, default=10,
                        suffix="мин"),
        ui.field.number("ext_minutes", "Окно продления после «!продлить»", min=5, max=180, default=30, suffix="мин"),
        ui.field.switch("notify_sales", "Сообщать мне о каждой выдаче", default=True),
        ui.field.section("Автовыставление", description="Товары, которые плагин создаёт сам в разделе «Автовыставление»."),
        ui.field.checkboxes("list_terms", "Сроки аренды на выбор покупателю",
                            [(str(h), ru) for h, (ru, _) in TERMS.items()], default=list(DEFAULTS["list_terms"])),
        ui.field.number("list_markup", "Наценка к цене MUVSell", min=0, max=500, default=30, suffix="%"),
        ui.field.number("list_category", "Категория GGSEL, если своя для игры не нашлась", min=0, default=0,
                        hint="ID категории из кабинета GGSEL. 0 — искать категорию по названию игры."),
    ])

    def _core(ctx):
        return Core(LovselHost(ctx))

    def _bg(fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    @app.on_start
    def _start(ctx):
        uid = str(getattr(ctx, "user_id", "") or "x")
        gen = _THREADS.get(uid, 0) + 1
        _THREADS[uid] = gen  # перезапуск плагина — старый поток увидит новый номер и выйдет

        def loop():
            fails = 0
            while _THREADS.get(uid) == gen:
                try:
                    _core(ctx).tick()
                    fails = 0
                except Exception as e:
                    fails += 1
                    if fails in (1, 10):
                        ctx.log(f"фоновая проверка: {e!r}", "warning")
                    if fails > 120:  # час подряд ошибок — плагин, скорее всего, выключен
                        return
                time.sleep(TICK_SEC)

        _bg(loop)

    @app.on("new_order")
    def _on_order(ctx, event):
        order = event.get("order") or event
        oid = order.get("id") or order.get("order_id")
        if oid:
            _bg(_core(ctx).on_order, str(oid), order.get("chat_id"))

    @app.on("new_message")
    def _on_message(ctx, event):
        msg = event.get("message") or {}
        author = str(msg.get("author") or "").lower()
        if author in ("seller", "me", "self", "shop", "продавец") or msg.get("seller"):
            return
        chat = event.get("chat_id") or msg.get("chat_id")
        text = str(msg.get("text") or "").strip()
        if chat and (text.startswith("!") or _psn_code_like(text)):
            _bg(_core(ctx).on_message, chat, msg.get("text"))

    @app.on("order_status")
    def _on_status(ctx, event):
        order = event.get("order") or {}
        if str(order.get("status")) in ("refunded", "returned") or order.get("is_refund"):
            _bg(_core(ctx)._refunds)

    def _offers(ctx):
        try:
            return [{"id": str(p["id"]), "title": p.get("title") or str(p["id"]), "price": p.get("price"),
                     "currency": p.get("currency")} for p in ctx.ggsel.products()]
        except Exception:
            return []

    @app.page("overview", "Обзор", icon="layout-dashboard")
    def overview(ctx, params):
        core = _core(ctx)
        st, cfg = core._st(), core.cfg()
        live = [r for r in st["rentals"] if not r.get("ended") and r["exp"] > _now()]
        live += [r for r in st["psn"] if r.get("status") in PSN_LIVE]
        today = st["stats"].get(datetime.now(MSK).strftime("%Y-%m-%d"), 0)
        blocks = []
        if not cfg.get("muvsell_key"):
            blocks.append(ui.card("Нужен API-ключ MUVSell", [
                ui.text("Создайте ключ на muvsell.store → Профиль → API и вставьте его в «Настройки» плагина.")],
                tone="warning"))
        blocks.append(ui.stats([
            ui.stat("Идут сейчас", len(live), icon="clock", page="rentals"),
            ui.stat("Выдано сегодня", today, icon="receipt"),
            ui.stat("Привязок", len(st["bindings"]), icon="link", page="bindings"),
            ui.stat("На паузе без аккаунтов", len(st["paused"]), icon="alert"),
        ]))
        blocks.append(ui.card("Как это работает", [
            ui.text("1. Создайте на GGSEL товар для аренды (без автовыдачи GGSEL — данные пришлёт плагин в чат заказа).\n"
                    "2. «Привязки» → «Добавить» → выберите товар, игру MUVSell и часы за 1 шт.\n"
                    "3. Покупатель оплатил — плагин берёт аренду на MUVSell и присылает логин и пароль в чат заказа. "
                    "Команды покупателя: !код, !время, !данные, !продлить, !офлайн, !помощь."),
            ui.text("Не хотите создавать товары руками — «Автовыставление»: отметьте игры, и плагин сам создаст товары "
                    "с обложкой, описанием, ценой с наценкой и выбором срока."),
            ui.actions([ui.button("Проверить подключение", action="check", variant="primary", icon="refresh-cw"),
                        ui.button("Привязки", page="bindings"), ui.button("Автовыставление", page="listing")]),
        ]))
        return blocks

    @app.action("check")
    def check(ctx, data):
        core = _core(ctx)
        api = core.api()
        if not api:
            raise ValidationError("Сначала вставьте API-ключ MUVSell в настройках плагина")
        bal, err = api.balance()
        if not bal:
            return ui.result("MUVSell: " + api.human(err), tone="danger")
        offers = _offers(ctx)
        return ui.result(f"MUVSell: {bal.get('username')}, баланс {bal.get('balanceRub', 0)} ₽ / "
                         f"{bal.get('balanceUsd', 0)} $. GGSEL: товаров {len(offers)}.", tone="success")

    BIND_EDIT = [ui.field.number("hours", "Часов за 1 шт", min=1, max=720),
                 ui.field.switch("auto_price", "Цена по наценке (каждые 30 мин)"),
                 ui.field.number("markup", "Наценка", min=0, max=500, suffix="%")]

    @app.page("bindings", "Привязки", icon="link")
    def bindings(ctx, params):
        st = _core(ctx)._st()
        paused = set(st["paused"])
        rows = [{"id": b["offer_id"], "offer": b.get("title") or b["offer_id"], "game": b["game"],
                 "kind": "Навсегда (оффлайн)" if b["kind"] == "offline" else f"GTA 6 на PS5, {b['hours']} ч за 1 шт"
                 if b["kind"] == "psn" else f"Аренда, {b['hours']} ч за 1 шт",
                 "hours": b.get("hours") or 0, "auto_price": bool(b.get("auto_price")), "markup": b.get("markup") or 0,
                 "state": ui.badge("Пауза — нет аккаунтов", "warning") if b["offer_id"] in paused
                 else ui.badge("Работает", "success") if b.get("enabled") else ui.badge("Выключена", "neutral"),
                 "enabled": bool(b.get("enabled"))} for b in st["bindings"].values()]
        return [ui.card(None, [ui.table(
            [ui.column("offer", "Товар GGSEL", subtitle="id"), ui.column("game", "Игра MUVSell"),
             ui.column("kind", "Что выдаётся"), ui.column("state", "Статус", format="badge"),
             ui.column("enabled", "Включена", format="switch", action="toggle_binding", sortable=False)],
            rows, searchable=True,
            row_actions=[ui.button("Изменить", variant="ghost", icon="edit",
                                   dialog=ui.editor("save_binding", BIND_EDIT, title="Привязка"))],
            row_menu=[ui.button("Удалить", "delete_binding", icon="trash", danger=True, confirm="Удалить привязку?")],
            toolbar=[ui.button("Добавить привязку", page="bind_new", variant="primary", icon="plus")],
            empty_state=ui.empty("Привязок пока нет", "Свяжите товар GGSEL с игрой MUVSell.", icon="link",
                                 action=ui.button("Добавить привязку", page="bind_new", variant="primary")),
        )], flush=True)]

    @app.page("bind_new", "Новая привязка", icon="plus", hidden=True)
    def bind_new(ctx, params):
        core = _core(ctx)
        rent, off, err = core.games()
        offers = _offers(ctx)
        if err == "no_key":
            return [ui.empty("Нужен API-ключ MUVSell", "Вставьте его в «Настройки» плагина.")]
        games = [(f"rent:{g['id']}", f"{g['name']} — аренда ({g.get('pricePerHourRub', '?')} ₽/ч, свободно {g.get('inStock', 0)})")
                 for g in rent] + [(f"off:{g['id']}", f"{g['name']} — навсегда, оффлайн") for g in off]
        return [ui.form("create_binding", [
            ui.field.select("offer_id", "Товар GGSEL", [(o["id"], f"{o['title']} · #{o['id']}") for o in offers],
                            searchable=True, required=True),
            ui.field.select("game", "Игра MUVSell", games, searchable=True, required=True),
            ui.field.number("hours", "Часов аренды за 1 шт", min=1, max=720, default=1,
                            hint="Покупатель взял 3 шт — получит 3 × часы. Опция товара со сроком («3 часа», «1 день») "
                                 "важнее этого числа. Для оффлайн-игр не используется."),
        ], submit="Создать привязку", action="create_binding",
            secondary=[ui.button("Отмена", page="bindings", variant="ghost")])]

    @app.action("create_binding")
    def create_binding(ctx, data):
        core = _core(ctx)
        offer = str(data.get("offer_id") or "")
        kind, _, gid = str(data.get("game") or "").partition(":")
        offers = {o["id"]: o for o in _offers(ctx)}
        if offer not in offers:
            raise ValidationError({"offer_id": "Выберите свой товар GGSEL"})
        rent, off, _ = core.games()
        g = next((x for x in (rent if kind == "rent" else off) if str(x.get("id")) == gid), None)
        if not g:
            raise ValidationError({"game": "Выберите игру MUVSell"})
        core.bind(offer, "offline" if kind == "off" else "rent", gid, g["name"], int(data.get("hours") or 1),
                  offers[offer]["title"])
        return ui.result("Привязка создана", page="bindings")

    @app.action("save_binding")
    def save_binding(ctx, data):
        b = _core(ctx).update_binding(str(data.get("id")), hours=int(data.get("hours") or 1),
                                      auto_price=bool(data.get("auto_price")), markup=float(data.get("markup") or 0))
        if not b:
            raise ValidationError("Привязка не найдена")
        return ui.result("Сохранено")

    @app.action("toggle_binding")
    def toggle_binding(ctx, data):
        row = data.get("row") or {}
        _core(ctx).update_binding(str(row.get("id") or data.get("id")), enabled=bool(data.get("value")))
        return ui.result("Привязка включена" if data.get("value") else "Привязка выключена")

    @app.action("delete_binding")
    def delete_binding(ctx, data):
        row = data.get("row") or {}
        _core(ctx).unbind(str(row.get("id") or data.get("id")))
        return ui.result("Привязка удалена")

    @app.page("listing", "Автовыставление", icon="upload")
    def listing(ctx, params):
        core = _core(ctx)
        rent, off, err = core.games()
        if err == "no_key":
            return [ui.empty("Нужен API-ключ MUVSell", "Вставьте его в «Настройки» плагина.")]
        st, cfg = core._st(), core.cfg()
        listed = {("rent" if b["kind"] == "psn" else b["kind"], b["game_id"]): b["offer_id"]
                  for b in st["bindings"].values() if b.get("listed")}
        terms = ", ".join(TERMS.get(int(t), (f"{t} ч",))[0] for t in cfg.get("list_terms") or [] if str(t).isdigit())
        rows = [{"id": f"rent:{g['id']}", "game": g["name"], "kind": "Аренда",
                 "price": f"от {(g.get('fromPrice') or {}).get('priceRub') or g.get('pricePerHourRub') or '?'} ₽",
                 "stock": int(g.get("inStock") or 0),
                 "state": ui.badge(f"Выставлена #{listed[('rent', str(g['id']))]}", "success")
                 if ("rent", str(g["id"])) in listed else ui.badge("Нет", "neutral")} for g in rent]
        rows += [{"id": f"off:{g['id']}", "game": g["name"], "kind": "Навсегда (оффлайн)",
                  "price": f"{g.get('priceRub', '?')} ₽", "stock": 1 if g.get("inStock") else 0,
                  "state": ui.badge(f"Выставлена #{listed[('offline', str(g['id']))]}", "success")
                  if ("offline", str(g["id"])) in listed else ui.badge("Нет", "neutral")} for g in off]
        blocks = [ui.card("Как выставить", [
            ui.text(f"Отметьте игры и нажмите «Выставить выбранные» (до {LIST_MAX} за раз). Плагин создаст товары GGSEL "
                    "с обложкой игры, описанием и инструкцией, ценой MUVSell + наценка "
                    f"{cfg.get('list_markup') or 0} % и выбором срока ({terms or '1 час'}), включит их и привяжет. "
                    "Сроки, наценка и запасная категория — в «Настройках»."),
        ]), ui.card(None, [ui.table(
            [ui.column("game", "Игра MUVSell"), ui.column("kind", "Что"), ui.column("price", "Цена MUVSell"),
             ui.column("stock", "Свободно", format="number", align="right"), ui.column("state", "На GGSEL", format="badge")],
            rows, searchable=True, selectable=True,
            bulk_actions=[ui.button("Выставить выбранные", action="list_games", variant="primary", icon="upload")],
            empty_state=ui.empty("Игр нет", "MUVSell не вернул каталог: " + HUMAN.get(err, err or "пусто")))], flush=True)]
        if st.get("list_log"):
            blocks.append(ui.card("Последние выставления", [ui.text("\n".join(st["list_log"][:20]))]))
        return blocks

    @app.action("list_games")
    def list_games(ctx, data):
        ids = [str(i) for i in data.get("ids") or [r.get("id") for r in data.get("rows") or []] if i]
        if not ids:
            raise ValidationError("Отметьте игры в таблице")
        if not _core(ctx).api():
            raise ValidationError("Сначала вставьте API-ключ MUVSell в настройках плагина")

        def run():
            report = _core(ctx).list_games(ids)
            ok = sum(1 for x in report if ": выставлена" in x)
            LovselHost(ctx).notify(f"Автовыставление: {ok} из {len(report)}", "\n".join(report)[:1500])

        _bg(run)
        return ui.result(f"Выставляю {min(len(ids), LIST_MAX)} шт. — займёт до {min(len(ids), LIST_MAX) * 5} с. "
                         "Итог придёт в уведомления и появится внизу этой страницы.", tone="success")

    @app.page("rentals", "Аренды", icon="clock")
    def rentals_page(ctx, params):
        st = _core(ctx)._st()
        rows = [{"id": f"{r['order']}:{r['login']}", "order": r["order"], "game": r["game"], "login": r["login"],
                 "hours": r.get("hours"), "ends": datetime.fromtimestamp(r["exp"], timezone.utc).isoformat(),
                 "state": ui.badge("Идёт", "success") if not r.get("ended") and r["exp"] > _now()
                 else ui.badge("Завершена", "neutral")} for r in reversed(st["rentals"])]
        rows = [{"id": f"psn:{r['order']}", "order": r["order"], "game": GTA_NAME, "login": "вход по коду PS5",
                 "hours": r.get("hours"), "ends": datetime.fromtimestamp(r["exp"], timezone.utc).isoformat() if r.get("exp")
                 else None, "state": ui.badge(PSN_STATE.get(r.get("status"), (r.get("status"), "neutral"))[0],
                                              PSN_STATE.get(r.get("status"), ("", "neutral"))[1])}
                for r in reversed(st["psn"])] + rows
        return [ui.card(None, [ui.table(
            [ui.column("order", "Заказ", format="code"), ui.column("game", "Игра"), ui.column("login", "Логин", format="code"),
             ui.column("hours", "Часов", format="number", align="right"), ui.column("ends", "До", format="datetime"),
             ui.column("state", "Статус", format="badge")],
            rows, searchable=True, empty_state=ui.empty("Аренд пока нет", "Они появятся после первой оплаты."))],
            flush=True)]

