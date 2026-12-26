# Дані для подання локалізації в LBK Launcher / KULI

Нижче зібрано всю технічну інформацію, яку зазвичай запитують адміністратори **LBK Launcher** (спільнота Little Bit / GGL / каталог KULI) під час додавання українізатора до лаунчера.

## Картка локалізації

* **Назва гри:** Nioh: Complete Edition
* **Steam AppID:** `485510`
* **Підтримувані платформи:** Steam, Epic Games Store (також працює під Wine/Proton на Steam Deck)
* **Версія локалізації:** `1.0.0`
* **Покриття:** 100% усіх текстів базової гри та всіх 3 DLC + Безодня + PvP + лаунчер (13 473 рядки), нативні шрифти (`І, і, Ї, ї, Є, є, Ґ, ґ`), 126 графічних текстур (головне меню, цитати, 48 босів, 41 банер місій).
* **Замінювана мова:** Російська (перемикається в самій грі: `SYSTEM → LANGUAGE SETTINGS → TEXT → Russian`, після чого одразу відображається як `Українська`).
* **Особливості перекладу:** Сучасна українська транскрипція з японської за системою О. Коваленка (без російської прокладки Поліванова), виправлені помилки офіційної локалізації, 0% російських залишків.
* **Тип дистрибутива:** Самодостатній патчер-інсталятор `Nioh_UK_Installer_v1.0.exe` (~1.8 МБ, .NET Framework 4.x, 0 зовнішніх залежностей, не містить оригінальних ресурсів гри).

## Команди тихого встановлення / видалення для інтеграції в LBK Launcher

Інсталятор підтримує повний консольний/тихий режим без вікон із коректними кодами повернення (`0` — успіх, `1` — помилка):

```text
Встановлення (стандартне):
  Nioh_UK_Installer_v1.0.exe --install "{GAME_DIR}" --silent

Встановлення (NSIS/Inno-сумісний формат):
  Nioh_UK_Installer_v1.0.exe /S /D="{GAME_DIR}"

Видалення (повне побайтове відновлення оригіналів з _ukrainizer_backup):
  Nioh_UK_Installer_v1.0.exe --restore "{GAME_DIR}" --silent

Перевірка стану:
  Nioh_UK_Installer_v1.0.exe --status "{GAME_DIR}"
```

## Які файли змінюються у теці гри

* `archive\archive_05.lnk` + `archive\load_inf_05.bin` (додаються 8 українських гліфів у 5 кириличних G1N-шрифтів)
* `archive\archive_19.lnk` + `archive\load_inf_19.bin` (18 текстових таблиць UTF-16LE)
* `launcher_data\bin\string\mes_steam_rus.bin` (якщо присутній — локалізація лаунчера)
* `archive\archive_13.lnk` (in-place оновлення 6 TLSK3100-пакетів: індекси `1985, 1492, 2727, 2176, 280, 1967` без зміни розміру архіву)
* Резервні копії створюються автоматично в `{GAME_DIR}\_ukrainizer_backup\` (усього ~93 МБ; повністю видаляються після `--restore`).

## Посилання (GitHub Releases)

* **Репозиторій (відкритий код):** https://github.com/fritzenko/nioh-ukrainian-localization
* **Сторінка релізу v1.0.0:** https://github.com/fritzenko/nioh-ukrainian-localization/releases/tag/v1.0.0
* **Пряме посилання на `.exe`:** https://github.com/fritzenko/nioh-ukrainian-localization/releases/download/v1.0.0/Nioh_UK_Installer_v1.0.exe
* **Пряме посилання на `.zip`:** https://github.com/fritzenko/nioh-ukrainian-localization/releases/download/v1.0.0/Nioh_UK_Installer_v1.0.zip
* **SHA-256 (`SHA256.txt`):** https://github.com/fritzenko/nioh-ukrainian-localization/releases/download/v1.0.0/SHA256.txt
  * `Nioh_UK_Installer_v1.0.exe`: `54913FA1A938A748C63FCB5FE9F6D7DBDDBB043BDDDCF4C7305F00DA7C6E0966`
  * `Nioh_UK_Installer_v1.0.zip`: `D0173A178193805BD7B97F755EE4DB27F6762DB4F7963A72EEE4A831B9AFF29E`

## Подання в LBK Launcher / KULI

Передайте адміністраторам **LBK Launcher / KULI** (через `kuli.com.ua`, `lbklauncher.com` або Telegram-канал спільноти) посилання на реліз вище та технічні параметри тихого режиму з цього файлу.
