"""Self-contained local maintenance report. No external resources or network calls."""
from html import escape
from base64 import urlsafe_b64encode
from pathlib import Path
from collections import defaultdict

def render_report(report, json_path):
    root = Path(report["root"]).resolve()
    def esc(value):
        return escape(str(value), quote=True)

    def path_for(value):
        if not value:
            return None
        try:
            path = (root / value).resolve()
            return path if path.is_relative_to(root) else None
        except (OSError, ValueError, RuntimeError):
            return None

    def link(path, label):
        """Open an existing containing directory through the trusted Explorer handler."""
        if path is None:
            return ""
        folder = path if path.is_dir() else path.parent
        while not folder.is_dir() and folder != folder.parent:
            folder = folder.parent
        if not folder.is_dir():
            return ""
        token = urlsafe_b64encode(str(folder).encode("utf-8")).decode("ascii").rstrip("=")
        return f'<a href="andrey-folder://open/{token}">{esc(label)}</a>'

    def nearest_folder(path):
        if path is None:
            return None
        if not path.is_dir() and path.suffix.lower() in {".mp3", ".lrc", ".txt"}:
            path = path.parent
        while path != root and not path.is_dir():
            path = path.parent
        return path if path.is_dir() else None

    groups = defaultdict(list)
    for key, label in (("issues", "Ошибка"), ("warnings", "Предупреждение")):
        for item in report.get(key, []):
            path = path_for(item.get("file"))
            folder = nearest_folder(path)
            groups[folder].append((key, label, item, path))

    cards = []
    for folder, items in sorted(groups.items(), key=lambda pair: (
            not any(x[0] == "issues" for x in pair[1]), str(pair[0]).casefold())):
        heading = str(folder.relative_to(root)) if folder is not None else "Общие проблемы"
        if heading == ".":
            heading = "Корень репертуара"
        body = []
        for key, label, item, path in items:
            details = []
            for field, title in (("pluses", "Плюсовки"), ("texts", "Тексты"),
                                 ("recovery", "Восстановление"), ("dest", "Назначение")):
                values = item.get(field)
                if not values:
                    continue
                if isinstance(values, str):
                    values = [values]
                entries = []
                for value in values:
                    candidate = path_for(value) if field in {"recovery", "dest"} else (
                        folder / value if folder is not None else None)
                    if candidate is not None:
                        candidate = path_for(str(candidate))
                    entries.append("<li>" + (link(candidate, value) if candidate is not None and candidate.is_file() else esc(value)) + "</li>")
                details.append(f"<p><strong>{title}</strong></p><ul>{''.join(entries)}</ul>")
            if item.get("diff"):
                changes = item["diff"]["rows"]
                diff_rows = []
                for change in changes:
                    old_no = change["old_line"] if change["old_line"] is not None else "—"
                    new_no = change["new_line"] if change["new_line"] is not None else "—"
                    diff_rows.append(f'<tr><td class="diff-old"><small>{esc(old_no)}</small> {esc(change["old"])}</td>'
                                     f'<td class="diff-new"><small>{esc(new_no)}</small> {esc(change["new"])}</td></tr>')
                source = esc(item.get("source", ""))
                details.append(f'<details><summary>Показать различия ({len(changes)})</summary>'
                               f'<p class="muted">Источник: {source}. Номера непустых строк и временных меток после нормализации.</p>'
                               f'<table class="diff"><thead><tr><th>Существующий LRC</th><th>Источник</th></tr></thead>'
                               f'<tbody>{"".join(diff_rows)}</tbody></table></details>')
            file_link = link(path, "Открыть папку файла в проводнике") if path is not None and path.is_file() else ""
            body.append(f'<div class="problem {key}"><strong class="status">{label}</strong>'
                        f'<p>{esc(item.get("stage", ""))} — {esc(item.get("reason", ""))}</p>'
                        f'<p class="path">{esc(item.get("file", ""))}</p>'
                        f'{file_link}{"".join(details)}</div>')
        folder_link = ""
        if folder is not None:
            folder_link = link(folder, "Открыть в проводнике")
        absolute = esc(str(folder)) if folder is not None else ""
        kind = "issues" if any(x[0] == "issues" for x in items) else "warnings"
        cards.append(f'<article data-kind="{kind}"><h2>{esc(heading)}</h2>'
                     f'<div class="links">{folder_link}</div><p class="path">{absolute}</p>'
                     f'{"".join(body)}</article>')

    def counts(values):
        labels = {"archive":"Перенос", "plus_write":"LRC плюсовок",
                  "plus_convert_cleanup":"Удаление исходника после проверки",
                  "write":"Запись LRC минусовок", "keep":"Без изменений",
                  "delete":"Очистка устаревших"}
        return "".join(f"<tr><td>{esc(labels.get(k,k))}</td><td>{esc(v)}</td></tr>"
                       for k, v in values.items()) or "<tr><td>Нет действий</td><td>0</td></tr>"
    category_rows = [r for r in report.get("category_moves", []) if r.get("status") in {"move", "moved"}]
    category_html = ""
    if category_rows:
        category_html = '<section class="panel"><h2>Перемещения папок по категориям</h2><table><tr><th>Откуда</th><th>Куда</th><th>Состояние</th></tr>' + "".join(
            f'<tr><td>{esc(r["source"])}</td><td>{esc(r["target"])}</td><td>{"Перемещено" if r["status"] == "moved" else "Запланировано"}</td></tr>' for r in category_rows) + '</table></section>'
    stage_html = "".join(f'<section class="panel"><h2>{esc(s["name"])}</h2><p>{esc(s["status"])}</p><table>{counts(s.get("summary", {}))}</table></section>' for s in report.get("stages", []))
    mode = "Выполнение" if report["apply"] else "Предпросмотр"
    result = ("Завершено" if report.get("completed") else "Не все операции завершены") if report["apply"] else "Репертуар не изменялся"
    return """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Обслуживание репертуара — отчёт</title>
<style>
:root{color-scheme:light dark;--bg:#f4f6f9;--panel:#fff;--fg:#202938;--muted:#586579;--border:#dce2ea;--link:#0759bd;--err:#a82222;--warn:#875300}
@media(prefers-color-scheme:dark){:root{--bg:#171b22;--panel:#222833;--fg:#e8edf5;--muted:#adb9ca;--border:#414b59;--link:#8fbaff;--err:#ffabab;--warn:#ffcf80}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:28px 20px}h1{font-size:28px;margin:0}h2{font-size:18px;margin:0 0 10px;overflow-wrap:anywhere}
p{margin:6px 0}.muted,.path{color:var(--muted)}.path{font-size:13px;overflow-wrap:anywhere;user-select:text}
a{color:var(--link);font-weight:600}a:focus-visible,input:focus-visible{outline:2px solid var(--link);outline-offset:3px}
.metrics,.summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px;margin:18px 0}
.metric,article,.panel{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px}
.metric strong{display:block;font-size:26px}.metric span{color:var(--muted)}article{margin:12px 0}
.problem{padding:10px 0 10px 14px;border-left:3px solid var(--border);margin-top:12px;overflow-wrap:anywhere}
.issues{border-color:var(--err)}.issues .status{color:var(--err)}.warnings{border-color:var(--warn)}.warnings .status{color:var(--warn)}
table{width:100%;border-collapse:collapse;font-size:14px}td{padding:6px;border-bottom:1px solid var(--border)}td:last-child{text-align:right}
input{width:100%;font:inherit;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--panel);color:var(--fg)}
details{margin:12px 0}summary{cursor:pointer;color:var(--link);font-weight:600}.diff{table-layout:fixed;margin:8px 0}.diff th{text-align:left;padding:8px}.diff td{width:50%;text-align:left;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}.diff-old{background:rgba(210,55,55,.12)}.diff-new{background:rgba(40,150,80,.12)}.diff small{color:var(--muted);font-variant-numeric:tabular-nums}.links{margin:8px 0}ul{margin:4px 0;padding-left:22px}[hidden]{display:none!important}
</style></head><body><main>""" + f"""
<h1>Обслуживание репертуара</h1><p class="muted">{esc(mode)} · {esc(json_path.stem)} · {esc(result)}</p>
<p class="path">{esc(root)}</p><p>{link(json_path, "Папка отчёта в проводнике")}</p>
<div class="metrics">
<div class="metric"><strong>{len(report.get("issues", []))}</strong><span>Ошибок</span></div>
<div class="metric"><strong>{len(report.get("warnings", []))}</strong><span>Предупреждений</span></div>
<div class="metric"><strong>{len(report.get("missing", []))}</strong><span>Без текста</span></div>
<div class="metric"><strong>{len(groups)}</strong><span>Проблемных мест</span></div></div>
<div class="summary">{stage_html}{category_html}<section class="panel"><h2>Запланировано</h2><table>{counts(report.get("planned_counts", {}))}</table></section>
""" + (f'<section class="panel"><h2>Фактически выполнено</h2><table>{counts(report.get("completed_counts", {}))}</table></section>' if report["apply"] else "") + """
</div><h2>Проблемы для ручного разбора</h2>
<p class="muted">Для ссылок на папки один раз установите обработчик andrey-folder из Скрипты/Личные/Открытие папок из HTML. Браузер может запросить разрешение на запуск Проводника. Файлы не открываются в браузере. В предпросмотре ссылка ведёт в существующую родительскую папку, если целевая ещё не создана.</p>
<label for="search">Поиск по песням, файлам и причинам</label>
<input id="search" type="search" placeholder="Например, Wonderful Life">
<p id="visible" aria-live="polite"></p>
""" + ("".join(cards) or '<p>Ошибок и предупреждений нет.</p>') + """
<script>
const input=document.getElementById('search'), cards=[...document.querySelectorAll('article')];
function filter(){const q=input.value.toLocaleLowerCase().trim();let n=0;for(const c of cards){c.hidden=!c.textContent.toLocaleLowerCase().includes(q);if(!c.hidden)n++;}document.getElementById('visible').textContent='Показано папок: '+n+' из '+cards.length;}
input.addEventListener('input',filter);filter();
</script></main></body></html>"""
