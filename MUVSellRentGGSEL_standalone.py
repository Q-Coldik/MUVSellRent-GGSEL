# -*- coding: utf-8 -*-
"""MUVSell Rent для GGSEL без Lovsel — на любом компьютере, VPS или хостинге с Python 3.9+.

Положите в одну папку два файла: MUVSellRentGGSEL.py (ядро) и этот, затем:
    python MUVSellRentGGSEL_standalone.py          — первый запуск спросит ключи и начнёт работать
    python MUVSellRentGGSEL_standalone.py help     — команды: привязки товаров, список игр, проверка
Нужны Seller ID и API-ключ GGSEL (кабинет продавца → Настройки API; там же внесите IP этого компьютера
в белый список) и API-ключ MUVSell (muvsell.store → Профиль → API). Сторонние библиотеки не нужны.
Настройки — muvsell_ggsel.json, данные — muvsell_ggsel_state.json рядом со скриптом."""

import hashlib
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from MUVSellRentGGSEL import (DEFAULTS, GG_V1, GG_V2, HUMAN, TICK_SEC, Core, Host, NetError,
                                  _list, _msk, _now, _ts)
except ImportError:
    sys.exit("Рядом нет MUVSellRentGGSEL.py — скачайте его: https://muvsell.store/downloads/MUVSellRentGGSEL.py")

NAME = "MUVSell Rent (GGSEL) — без Lovsel"
VERSION = "0.3.0"
DESCRIPTION = "Запуск плагина MUVSell для GGSEL на своём ПК, VPS или хостинге: кладётся рядом с MUVSellRentGGSEL.py, сам входит в GGSEL Seller API, следит за продажами и чатами, умеет автовыставление товаров (list-games). Python 3.9+, без сторонних библиотек."
COMPAT = "Python 3.9+"


class StandaloneHost(Host):
    """Свой вход в GGSEL Seller API, файлы рядом со скриптом, уведомления — в консоль и (если задан) в Telegram."""

    def __init__(self, folder):
        self.folder = folder
        self.cfg_path = os.path.join(folder, "muvsell_ggsel.json")
        self.state_path = os.path.join(folder, "muvsell_ggsel_state.json")
        self.conf = self._read(self.cfg_path) or {}
        self.token, self.token_until = "", 0.0
        self.lock = threading.RLock()

    @staticmethod
    def _read(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    @staticmethod
    def _private(path):
        """Файл только для владельца (0600): в настройках — ключи GGSEL и MUVSell, в данных — логины и пароли."""
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.chmod(path, 0o600)  # файл мог остаться от старой версии с правами 0644
        except OSError:
            pass
        return os.fdopen(fd, "w", encoding="utf-8")

    def write_conf(self):
        with self._private(self.cfg_path) as f:
            json.dump(self.conf, f, ensure_ascii=False, indent=2)

    # --- HTTP без сторонних библиотек
    def http(self, method, url, headers=None, body=None, timeout=20):
        import urllib.error
        import urllib.request
        data = json.dumps(body).encode() if body is not None else None
        h = {"Accept": "application/json", **(headers or {})}
        if data is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        px = str(self.conf.get("proxy") or "").strip()
        opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({"http": px, "https": px})] if px else []))
        try:
            with opener.open(req, timeout=timeout) as r:
                code, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise NetError(str(e))
        try:
            return code, json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            return code, {}

    def fetch(self, url):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 MUVSellRentGGSEL"})
        px = str(self.conf.get("proxy") or "").strip()
        opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({"http": px, "https": px})] if px else []))
        try:
            with opener.open(req, timeout=30) as r:
                return r.read(6 * 1024 * 1024)
        except (urllib.error.URLError, OSError) as e:
            raise NetError(str(e))

    def _login(self):
        if self.token and _now() < self.token_until - 120:
            return self.token
        ts = str(int(_now()))
        sign = hashlib.sha256((str(self.conf["ggsel_api_key"]) + ts).encode()).hexdigest()
        code, data = self.http("POST", GG_V1 + "/apilogin", body={"seller_id": int(self.conf["seller_id"]),
                                                                    "timestamp": ts, "sign": sign})
        if code != 200 or not data.get("token"):
            raise RuntimeError(f"вход в GGSEL Seller API не удался: {data.get('retdesc') or data.get('desc') or code}")
        self.token = data["token"]
        self.token_until = _ts(data.get("valid_thru")) or _now() + 3600
        return self.token

    def gg(self, method, path, params=None, body=None, version="v1"):
        from urllib.parse import urlencode
        params = dict(params or {})
        if version == "v1":
            params["token"] = self._login()
            url, headers = GG_V1 + path, {"locale": "ru"}
        else:
            url, headers = GG_V2 + path, {"Authorization": str(self.conf["ggsel_api_key"]), "locale": "ru"}
        code, data = self.http(method, url + ("?" + urlencode(params) if params else ""), headers, body)
        if code == 401 and version == "v1":
            self.token = ""
        if code >= 400:
            raise RuntimeError(f"GGSEL {method} {path}: HTTP {code} {str(data)[:200]}")
        return data

    def load(self):
        return self._read(self.state_path) or {}

    def save(self, state):
        tmp = self.state_path + ".tmp"
        with self._private(tmp) as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, self.state_path)

    def settings(self):
        return {k: self.conf.get(k, v) for k, v in DEFAULTS.items()}

    def notify(self, title, body=""):
        self.log(f"{title} {body}".strip(), "warning")
        tok, chat = self.conf.get("telegram_token"), self.conf.get("telegram_chat_id")
        if tok and chat:
            try:
                self.http("POST", f"https://api.telegram.org/bot{tok}/sendMessage",
                          body={"chat_id": chat, "text": f"{title}\n{body}".strip()}, timeout=15)
            except NetError:
                pass


def _poll_sales(core, host):
    """Новые продажи из GGSEL (seller-last-sales) → core.on_order. Первый запуск только запоминает старые."""
    data = host.gg("GET", "/seller-last-sales", params={"seller_id": host.conf["seller_id"], "top": 50, "group": "false"})
    ids = [str(s.get("invoice_id")) for s in _list(data, "sales") if s.get("invoice_id")]
    st = core._st()
    if not st["t"].get("sales_init"):
        with host.lock:
            st = core._st()
            st["done"] = list(dict.fromkeys(st["done"] + ids))
            st["t"]["sales_init"] = _now()
            core._save(st)
        return
    for inv in reversed(ids):
        if inv not in st["done"]:
            core.on_order(inv)


def _poll_chats(core, host):
    """Новые сообщения покупателей (debates) → core.on_message."""
    data = host.gg("GET", "/debates/v2/chats", params={"filter_new": 1, "pagesize": 50, "page": 1})
    for chat in _list(data, "items"):
        if not int(chat.get("cnt_new") or 0):
            continue
        inv = str(chat.get("id_i"))
        st = core._st()
        last = int(st["t"].get(f"m:{inv}", 0))
        msgs = _list(host.gg("GET", "/debates/v2", params={"id_i": int(inv), "count": 20}), "items", "messages")
        fresh = sorted((m for m in msgs if int(m.get("id") or 0) > last), key=lambda m: int(m.get("id") or 0))
        if fresh:
            with host.lock:
                st = core._st()
                st["t"][f"m:{inv}"] = int(fresh[-1]["id"])
                core._save(st)
        if not last:  # первый взгляд на чат — старые сообщения не отвечаем
            fresh = [m for m in fresh if _now() - _ts(m.get("date_written")) < 600]
        for m in fresh:
            if int(m.get("buyer") or 0) and not int(m.get("deleted") or 0):
                core.on_message(inv, m.get("message"))


def _setup(host):
    if not sys.stdin or not sys.stdin.isatty():
        sys.exit(f"Нет настроек: заполните {host.cfg_path} (seller_id, ggsel_api_key, muvsell_key) и запустите снова.")
    print("Первый запуск MUVSell Rent для GGSEL.\nGGSEL: кабинет продавца → Настройки API — там Seller ID и API-ключ. "
          "Внесите IP этого компьютера в белый список IP там же.")
    host.conf["seller_id"] = input("Seller ID GGSEL: ").strip()
    host.conf["ggsel_api_key"] = input("API-ключ GGSEL: ").strip()
    host.conf["muvsell_key"] = input("API-ключ MUVSell (muvsell.store → Профиль → API): ").strip()
    tg = input("Telegram-бот для уведомлений — токен (Enter — пропустить): ").strip()
    if tg:
        host.conf["telegram_token"] = tg
        host.conf["telegram_chat_id"] = input("Ваш chat_id в Telegram: ").strip()
    host.write_conf()
    print(f"Сохранено в {host.cfg_path}\n")


USAGE = """Команды:
  python MUVSellRentGGSEL_standalone.py                       — работать (Ctrl+C — стоп)
  python MUVSellRentGGSEL_standalone.py check                 — проверить GGSEL и MUVSell
  python MUVSellRentGGSEL_standalone.py offers                — мои товары GGSEL
  python MUVSellRentGGSEL_standalone.py games [поиск]         — игры MUVSell (аренда и оффлайн)
  python MUVSellRentGGSEL_standalone.py bind <товар> <игра> <часы за 1 шт>   — привязать товар к аренде
                                       (GTA 6 на PS5: игра gta6-ps5 — покупатель пришлёт в чат код с экрана PS5)
  python MUVSellRentGGSEL_standalone.py bind-offline <товар> <игра>           — привязать товар к оффлайн-игре навсегда
  python MUVSellRentGGSEL_standalone.py price <товар> <наценка %|off>         — цена товара по наценке к MUVSell
  python MUVSellRentGGSEL_standalone.py unbind <товар>
  python MUVSellRentGGSEL_standalone.py list                  — привязки и активные аренды
  python MUVSellRentGGSEL_standalone.py list-games <игра> [<игра> …]          — автовыставление: создать товары GGSEL
        (с обложкой, описанием, ценой + наценка и выбором срока) и привязать; off:<игра> — оффлайн-игра навсегда.
        Сроки, наценка, запасная категория — list_terms, list_markup, list_category в muvsell_ggsel.json
<игра> — id или часть названия, <товар> — номер товара GGSEL. Настройки — в muvsell_ggsel.json."""


def _find_game(items, q):
    q = str(q).lower()
    exact = [g for g in items if str(g.get("id")).lower() == q]
    return exact or [g for g in items if q in str(g.get("name", "")).lower()]


def main(argv):
    host = StandaloneHost(os.path.dirname(os.path.abspath(__file__)))
    if not all(host.conf.get(k) for k in ("seller_id", "ggsel_api_key", "muvsell_key")):
        _setup(host)
    core = Core(host)
    cmd = argv[0] if argv else "run"
    if cmd in ("-h", "--help", "help"):
        return print(USAGE)
    if cmd == "check":
        bal, err = core.api().balance()
        print("MUVSell:", f"{bal.get('username')}, {bal.get('balanceRub', 0)} ₽ / {bal.get('balanceUsd', 0)} $"
              if bal else core.api().human(err))
        data = host.gg("GET", "/offers", params={"limit": 1}, version="v2")
        print("GGSEL: вход работает, товаров:", (data.get("pagination") or {}).get("total_count", "?"))
        return
    if cmd == "offers":
        page = 1
        while True:
            data = host.gg("GET", "/offers", params={"page": page, "limit": 100}, version="v2")
            for o in _list(data, "data"):
                print(f"{o.get('id'):>12}  {o.get('status', ''):8}  {o.get('price', '')} ₽  {o.get('title_ru') or o.get('title_en')}")
            if not (data.get("pagination") or {}).get("has_next_page"):
                return
            page += 1
    if cmd == "games":
        rent, off, err = core.games()
        q = " ".join(argv[1:]).lower()
        for g in rent:
            if q in g["name"].lower():
                print(f"аренда   {g['id']:>28}  {g['name']}  ({g.get('pricePerHourRub')} ₽/ч, свободно {g.get('inStock', 0)})")
        for g in off:
            if q in g["name"].lower():
                print(f"оффлайн  {g['id']:>28}  {g['name']}")
        return err and print("MUVSell:", HUMAN.get(err, err))
    if cmd in ("bind", "bind-offline"):
        if len(argv) < (4 if cmd == "bind" else 3):
            return print(USAGE)
        rent, off, _ = core.games()
        found = _find_game(rent if cmd == "bind" else off, argv[2])
        if len(found) != 1:
            return print("Игра не найдена" if not found else "Подходит несколько игр: " + ", ".join(
                f"{g['name']} ({g['id']})" for g in found[:10]))
        g = found[0]
        core.bind(argv[1], "rent" if cmd == "bind" else "offline", g["id"], g["name"],
                  int(argv[3]) if cmd == "bind" else 0)
        return print(f"Готово: товар {argv[1]} → {g['name']}" + (f", {argv[3]} ч за 1 шт" if cmd == "bind" else ", навсегда"))
    if cmd == "price" and len(argv) >= 3:
        on = argv[2].lower() != "off"
        b = core.update_binding(argv[1], auto_price=on, markup=float(argv[2].rstrip("%")) if on else 0)
        return print("Привязка не найдена" if not b else f"Цена по наценке: {'вкл, ' + argv[2] + ' %' if on else 'выкл'}")
    if cmd == "unbind" and len(argv) >= 2:
        return print("Удалено" if core.unbind(argv[1]) else "Привязка не найдена")
    if cmd == "list":
        st = core._st()
        for b in st["bindings"].values():
            print(f"{b['offer_id']:>12}  {'вкл ' if b.get('enabled') else 'выкл'}  {b['game']}  "
                  + ("навсегда" if b["kind"] == "offline" else f"{b['hours']} ч/шт")
                  + ("  [пауза: нет аккаунтов]" if b["offer_id"] in st["paused"] else ""))
        for r in st["rentals"]:
            if not r.get("ended") and r["exp"] > _now():
                print(f"  аренда #{r['order']}: {r['game']} {r['login']} — до {_msk(r['exp'])}")
        for r in st.get("psn") or []:
            if r.get("status") in ("await_code", "approving", "active", "ending"):
                print(f"  GTA 6 (PS5) #{r['order']}: {r['status']}" + (f" — до {_msk(r['exp'])}" if r.get("exp") else ""))
        return
    if cmd == "list-games" and len(argv) >= 2:
        rent, off, err = core.games()
        ids = []
        for q in argv[1:]:
            kind, q = ("off", q[4:]) if q.startswith("off:") else ("rent", q)
            found = _find_game(rent if kind == "rent" else off, q)
            if len(found) != 1:
                print(f"{q}: " + ("игра не найдена" if not found else "подходит несколько: " + ", ".join(
                    f"{g['name']} ({g['id']})" for g in found[:10])))
                continue
            ids.append(f"{kind}:{found[0]['id']}")
        for line in core.list_games(ids) if ids else []:
            print(line)
        return
    if cmd != "run":
        return print(USAGE)
    print(f"MUVSell Rent для GGSEL {VERSION} работает. Ctrl+C — остановить.")
    last = {"sales": 0.0, "chats": 0.0, "tick": 0.0}
    errors = {}
    while True:
        for key, every, fn in (("sales", 20, lambda: _poll_sales(core, host)), ("chats", 10, lambda: _poll_chats(core, host)),
                               ("tick", TICK_SEC, core.tick)):
            if _now() - last[key] < every:
                continue
            last[key] = _now()
            try:
                fn()
                errors.pop(key, None)
            except Exception as e:
                n = errors[key] = errors.get(key, 0) + 1
                if n in (1, 30):
                    host.log(f"{key}: {e}", "error")
        time.sleep(2)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        print("\nОстановлено.")
