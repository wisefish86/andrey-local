import os
import sys
import pathlib
import zipfile
import logging
import webbrowser
import urllib.parse
import json
from datetime import datetime
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from order_windows import wait_for_unlocked, copy_file, message, open_yandex_disk

# Попытка импортировать модули для проверки версии
try:
    import win32com.client
    import re
    HAS_PYWIN32 = True
except ImportError:
    HAS_PYWIN32 = False

# ================= НАСТРОЙКИ =================
ITEMS_FILENAME = "- Позиции заказа.txt"          # оставляем в папке и в архиве
EXCLUDE_PATTERN = "- Действия с заказом после заверения"
EXCLUDE_EXTENSIONS = ['.ini', '.ico']            # расширения, которые не включать в архив
EXCLUDE_FILES = []                                # конкретные файлы для исключения (нет)
EXCLUDE_FILE_PREFIXES = ["~$", ".~lock."]        # временные файлы Office/LibreOffice
EXCLUDE_SUFFIXES = [".tmp"]                      # временные расширения
CDR_PREFIX = "[на печать]"                        # префикс для проверяемых файлов
CHECK_CDR_VERSION = True                          # проверять ли версию CorelDRAW
LOG_FILENAME = "archive.log"
YANDEX_DISK_SHORTCUT = pathlib.Path(os.environ.get("ORDER_YANDEX_DISK_SHORTCUT", r"D:\YandexDisk\Ресурсы\Автоматизация\Ярлыки программ для Listary\Яндекс.Диск.lnk"))

EMAILS_FILENAME = "- Emails для согласования.txt"
ORDER_JSON_FILENAME = "- Данные заказа.json"
LEGACY_JSON_FILENAME = "- Позиции заказа.json"
PRODUCTION_EMAIL = "made@magazinot.ru"

# Шаблон тела письма в производство
PRODUCTION_BODY = """Ссылка на макет - CCCCCCCCCC"""
# =============================================


# --- Функция проверки версии CDR через Windows Properties ---
def get_cdr_version_windows(file_path):
    """Возвращает версию CDR-файла или None и сообщение об ошибке."""
    if not HAS_PYWIN32:
        return None, "Модуль win32com.client не установлен"
    try:
        shell = win32com.client.Dispatch("Shell.Application")
        namespace = shell.NameSpace(str(file_path.parent))
        item = namespace.ParseName(str(file_path.name))
        if not item:
            return None, "Не удалось получить доступ к файлу через Shell"

        # Ищем поле с версией (перебираем индексы до 300)
        version_str = None
        for i in range(0, 300):
            prop_name = namespace.GetDetailsOf(None, i)
            if prop_name and ("Версия файла" in prop_name or "File version" in prop_name):
                version_str = namespace.GetDetailsOf(item, i)
                if version_str:
                    break

        if not version_str:
            return None, "Не найдено поле 'Версия файла'"

        match = re.search(r'(\d+)', version_str)
        if match:
            return int(match.group(1)), None
        else:
            return None, f"Не удалось распознать версию из строки: {version_str}"
    except Exception as e:
        return None, f"Ошибка при чтении свойств: {e}"


def check_cdr_versions(folder):
    """
    Проверяет все CDR-файлы с префиксом CDR_PREFIX на соответствие версии 20.
    Возвращает список предупреждений (пустой, если всё хорошо).
    """
    if not CHECK_CDR_VERSION:
        return []
    if not HAS_PYWIN32:
        logger.warning("Проверка версий CDR отключена: модуль win32com.client не установлен.")
        return []

    # Находим все .cdr файлы с префиксом
    cdr_files = list(folder.glob(f"{CDR_PREFIX} *.cdr")) + list(folder.glob(f"{CDR_PREFIX} *.CDR"))

    logger.info(f"Найдено CDR-файлов с префиксом '{CDR_PREFIX}': {len(cdr_files)}")
    for f in cdr_files:
        logger.debug(f"  - {f.name}")

    if not cdr_files:
        return []  # нет файлов с префиксом – считаем ок

    warnings = []
    for cdr in cdr_files:
        version, error = get_cdr_version_windows(cdr)
        if error:
            warnings.append(f"{cdr.name} – ошибка: {error}")
        elif version != 20:
            warnings.append(f"{cdr.name} – версия {version}, требуется 20")
    return warnings


def is_folder_empty(folder_path):
    """Проверяет, пуста ли папка (включая подпапки без файлов)."""
    for item in folder_path.rglob('*'):
        if item.is_file():
            return False
    return True


def is_temp_file(file_path: pathlib.Path) -> bool:
    """Возвращает True, если файл является временным (Office lock, .tmp и т. п.)."""
    name = file_path.name
    for prefix in EXCLUDE_FILE_PREFIXES:
        if name.startswith(prefix):
            return True
    if file_path.suffix.lower() in EXCLUDE_SUFFIXES:
        return True
    return False


def create_archive(source_folder, archive_name, exclude_pattern, exclude_exts, exclude_files):
    """Создаёт ZIP-архив без сжатия ВНУТРИ папки заказа, исключая определённые файлы и расширения."""
    archive_path = source_folder / f"{archive_name}.zip"
    # Публикуем ZIP только после успешной записи всех файлов.
    fd, temp_name = tempfile.mkstemp(prefix=".order_archive_", suffix=".tmp", dir=source_folder)
    os.close(fd)
    temp_path = pathlib.Path(temp_name)
    try:
        with zipfile.ZipFile(temp_path, 'w', zipfile.ZIP_STORED) as zipf:
            for file_path in source_folder.rglob('*'):
                if not file_path.is_file():
                    continue
                if file_path in (archive_path, temp_path):
                    continue
                if file_path.suffix.lower() in exclude_exts:
                    continue
                if file_path.name in exclude_files or is_temp_file(file_path):
                    continue
                if exclude_pattern in file_path.name:
                    continue
                zipf.write(file_path, file_path.relative_to(source_folder))
        os.replace(temp_path, archive_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()
    return archive_path


def get_greeting_and_wish():
    """
    Возвращает кортеж (приветствие, пожелание).
    Пожелание может быть пустой строкой.
    """
    now = datetime.now()
    hour = now.hour
    weekday = now.weekday()  # 0=Пн ... 6=Вс

    # Приветствие
    if 5 <= hour < 10:
        greeting = "Доброе утро!"
    elif 10 <= hour < 12:
        greeting = "Здравствуйте!"
    elif 12 <= hour < 18:
        greeting = "Добрый день!"
    elif 18 <= hour < 24:
        greeting = "Добрый вечер!"
    else:
        greeting = "Здравствуйте!"

    # Пожелание
    if 0 <= hour < 5:
        wish = ""
    elif weekday in (5, 6):
        # Сб или Вс — весь день
        wish = "Хороших выходных!"
    elif weekday == 4 and hour >= 18:
        # Пятница вечером
        wish = "Хороших выходных!"
    elif hour >= 18:
        # Пн–Чт вечером
        wish = "Хорошего вечера!"
    else:
        # Пн–Пт днём
        wish = "Хорошего дня!"

    return greeting, wish


def read_emails_from_file(file_path):
    """Читает файл с email-ами (через запятую). Возвращает список."""
    if not file_path.exists():
        return []
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read().strip()
        return [e.strip() for e in content.split(',') if e.strip()]
    except Exception as e:
        logger.error(f"Ошибка чтения {file_path}: {e}")
        return []


def was_sent_for_approval_today(folder):
    """Проверяет, была ли последняя отправка на согласование сегодня."""
    json_file = folder / ORDER_JSON_FILENAME
    if not json_file.exists():
        json_file = folder / LEGACY_JSON_FILENAME
    if not json_file.exists():
        logger.info(f"{ORDER_JSON_FILENAME} не найден: приветствие оставляем.")
        return False

    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)

        last_sent_at = data.get('approval', {}).get('last_sent_at')
        if not last_sent_at:
            logger.info("В JSON нет даты последней отправки на согласование: приветствие оставляем.")
            return False

        last_dt = datetime.fromisoformat(last_sent_at)
        same_day = last_dt.date() == datetime.now().date()
        logger.info(f"Последнее согласование: {last_sent_at}; сегодня: {'да' if same_day else 'нет'}")
        return same_day
    except Exception as e:
        logger.error(f"Не удалось прочитать историю согласований: {e}")
        return False


def create_mailto_link(to_emails, subject, body):
    """Формирует стандартную mailto-ссылку без cc."""
    recipients = ",".join(to_emails)
    params = {
        'subject': subject,
        'body': body,
    }
    query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    return f"mailto:{recipients}?{query}"


# --- Настройка логирования ---
script_path = pathlib.Path(__file__).resolve()
script_dir = script_path.parent
log_file = script_dir / LOG_FILENAME

logger = logging.getLogger('archive')
logger.setLevel(logging.DEBUG)

file_handler = logging.FileHandler(log_file, encoding='utf-8', mode='a')
file_handler.setLevel(logging.DEBUG)
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)

logger.info("=== Archive started ===")

# --- Получение целевой папки ---
if len(sys.argv) > 1:
    raw_arg = sys.argv[1]
    folder_str = raw_arg.strip().strip('"').strip()
    folder = pathlib.Path(folder_str)
    if not folder.is_absolute():
        folder = (script_dir / folder).resolve()
else:
    logger.error("No target folder passed.")
    sys.exit(1)

logger.info(f"Working folder: {folder}")

if not folder.exists() or not folder.is_dir():
    logger.error("Target folder does not exist or is not a directory.")
    sys.exit(1)

# --- Проверка блокировок до работы с файлами ---
if not wait_for_unlocked(folder, logger):
    logger.info("Операция отменена пользователем.")
    sys.exit(0)

# --- Переменная для хранения пути к файлу ошибок (если будет создан) ---
error_file_path = None

# --- Проверка версий CDR-файлов с префиксом ---
warnings = check_cdr_versions(folder)
if warnings:
    logger.warning("Обнаружены проблемы с CDR-файлами (версия не 20 или ошибка чтения):")
    for w in warnings:
        logger.warning(f"  - {w}")
    # Создаём файл-предупреждение в папке заказа
    error_file_path = folder / "ОШИБКИ.txt"
    try:
        with open(error_file_path, 'w', encoding='utf-8') as f:
            f.write("Обнаружены проблемы с CDR-файлами (версия не 20 или ошибка чтения):\n")
            for w in warnings:
                f.write(f"- {w}\n")
            f.write("\nПожалуйста, пересохраните их в версии 20 (CorelDRAW 2018) перед отправкой в производство.")
        logger.info(f"Создан файл-предупреждение: {error_file_path.name}")
    except Exception as e:
        logger.error(f"Не удалось создать файл-предупреждение: {e}")
        error_file_path = None
else:
    logger.info("Все CDR-файлы с префиксом '%s' имеют версию 20 (или проверка не выполнялась).", CDR_PREFIX)

# --- "Позиции заказа.txt" оставляем в папке и в архиве ---
items_file = folder / ITEMS_FILENAME
if items_file.exists():
    logger.info(f"Keeping {ITEMS_FILENAME} (not removed)")
else:
    logger.info(f"{ITEMS_FILENAME} not found")

# --- Проверка папки "файлы" и удаление, если пуста ---
files_folder = folder / "файлы"
if files_folder.exists() and files_folder.is_dir():
    if is_folder_empty(files_folder):
        try:
            files_folder.rmdir()
            logger.info("Removed empty 'файлы' folder")
        except Exception as e:
            logger.error(f"Cannot remove 'файлы' folder: {e}")
    else:
        logger.info("'файлы' folder is not empty, keeping it")

# --- Проверка: может, архив уже существует (собран вручную) ---
expected_archive_path = folder / f"{folder.name}.zip"
if expected_archive_path.exists():
    archive_path = expected_archive_path
    logger.info(f"Архив уже существует, пересоздание пропущено: {archive_path}")
else:
    # --- Создание архива ВНУТРИ папки заказа с учётом исключений ---
    while True:
        try:
            archive_path = create_archive(folder, folder.name, EXCLUDE_PATTERN, EXCLUDE_EXTENSIONS, EXCLUDE_FILES)
            logger.info(f"Archive created inside order folder: {archive_path}")
            break
        except OSError as e:
            logger.error(f"Архив не создан: {e}")
            if not wait_for_unlocked(folder, logger):
                sys.exit(0)
            if input("Устраните ошибку. Enter — повторить создание архива, 0 — отменить: ").strip() == "0":
                sys.exit(0)

# --- Открытие почтового клиента: письмо в производство ---
archive_name_without_ext = archive_path.stem
subject = f"Макет, {archive_name_without_ext}"
mailto_link = create_mailto_link([PRODUCTION_EMAIL], subject, PRODUCTION_BODY)

logger.info(f"Opening mail client (production): {mailto_link}")
try:
    webbrowser.open(mailto_link)
    logger.info("Mail client (production) opened successfully.")
except Exception as e:
    logger.error(f"Failed to open mail client (production): {e}")

# --- Письмо заказчику: только если нет проблем с CDR и есть email-ы ---
if error_file_path and error_file_path.exists():
    logger.info("Пропускаем письмо заказчику: есть ОШИБКИ.txt")
else:
    emails_file = folder / EMAILS_FILENAME
    new_json = folder / ORDER_JSON_FILENAME
    if new_json.exists():
        try:
            with open(new_json, encoding="utf-8-sig") as f:
                to_emails = json.load(f).get("emails", [])
        except (OSError, ValueError, TypeError) as e:
            logger.error(f"Ошибка чтения JSON заказа: {e}")
            to_emails = []
    else:
        to_emails = read_emails_from_file(emails_file)
    if not to_emails:
        logger.warning(
            f"Файл {EMAILS_FILENAME} не найден, пуст или без валидных адресов. "
            f"Письмо заказчику не отправляем."
        )
    else:
        greeting, wish = get_greeting_and_wish()
        approved_today = was_sent_for_approval_today(folder)

        if approved_today:
            logger.info("Сегодня уже отправляли макет на согласование — повторное приветствие убираем.")
        else:
            logger.info(f"Приветствие: {greeting}; пожелание: {wish or '(нет)'}")
        try:
            template = (script_dir / "Шаблон сообщения.txt").read_text(encoding="utf-8-sig")
            body = template.replace("{greeting}", "" if approved_today else greeting + "\n\n")
            body = body.replace("{wish}", wish + "\n\n" if wish else "").strip()
            if not body:
                raise ValueError("Шаблон сообщения пуст")
        except (OSError, ValueError) as e:
            logger.error(f"Ошибка шаблона письма заказчику: {e}")
            message(f"Письмо заказчику не создано: {e}", error=True)
            body = None

        if body is not None:
            customer_subject = f"Макет отправлен в печать, {folder.name}"
            customer_mailto = create_mailto_link(to_emails, customer_subject, body)

            logger.info(f"Получатели (заказчик): {', '.join(to_emails)}")
            logger.debug(f"Customer mailto: {customer_mailto}")
            try:
                webbrowser.open(customer_mailto)
                logger.info("Mail client (customer) opened successfully.")
            except Exception as e:
                logger.error(f"Failed to open mail client (customer): {e}")

# --- Если был создан файл ошибок, открываем его ---
if error_file_path and error_file_path.exists():
    try:
        os.startfile(str(error_file_path))
        logger.info(f"Opened error file: {error_file_path.name}")
    except Exception as e:
        logger.error(f"Failed to open error file: {e}")

# --- Передача архива в буфер, Яндекс.Диск открывается последним ---
try:
    copy_file(archive_path)
    logger.info("Архив скопирован как файл: %s", archive_path)
except (OSError, ValueError, TimeoutError) as e:
    logger.error("Не удалось скопировать архив: %s", e)
    message(f"Архив сохранён: {archive_path}\n\nНе удалось скопировать в буфер обмена: {e}", error=True)
    sys.exit(1)

message("Архив скопирован в буфер обмена.\n\nВыберите нужную папку в Яндекс.Диске и нажмите Ctrl+V.")
try:
    open_yandex_disk(YANDEX_DISK_SHORTCUT)
    logger.info("Запуск приложения Яндекс.Диск инициирован.")
except OSError as e:
    logger.warning("Архив готов и скопирован. Не удалось запустить Яндекс.Диск: %s", e)
    message("Архив скопирован. Откройте приложение Яндекс.Диск вручную и нажмите Ctrl+V.")

logger.info("=== Archive finished ===")
