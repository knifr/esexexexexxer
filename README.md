# Pixel Battle (Python)

Запуск: `pip install -r requirements.txt` и `python bot.py`.

На Render: Language = Python, Build Command = `pip install -r requirements.txt`, Start Command = `python bot.py`. Файл `bot.py` должен лежать в корне репозитория.

Переменные: `BOT_TOKEN` (бот из @BotFather, нужен для входа, каналов и оплаты звёздами), `ADMIN_TOKEN` (пароль страницы `/admin`), необязательные `MIN_MEMBERS` (10), `START_CELLS` (30), `GRACE_HOURS` (24), `SOLO_PAYWALL` (`0` отключает ограничение игры без клана), `DATA_DIR`.

Очки: 1 пиксель = 1 очко, предмет стоит 1000 очков или Telegram Stars (цены `PRICE` и `STARS` в начале `bot.py`).
Модерация: картинки кланов появляются на `/admin`, там ты выбираешь место на карте.
