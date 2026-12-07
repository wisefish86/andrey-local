"""Sequential repertoire maintenance; one report and one instance."""
from __future__ import annotations
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from contextlib import contextmanager

HERE = Path(__file__).resolve().parent
MODULES = HERE / "modules"
sys.path.insert(0,str(MODULES))
from html_report import render_report
from report_diagnostics import deduplicate_diagnostics
from update_lyrics import atomic, open_chrome
CONFIG = HERE / "config.json"
DATA = HERE / "data"

@contextmanager
def lock():
    DATA.mkdir(parents=True,exist_ok=True)
    with (DATA/"maintenance.lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            if not f.read(1):
                f.write(b"0"); f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--open-report",action="store_true")
    parser.add_argument("--only-lyrics",action="store_true",help="Только папки TXT/+ и файлы LRC, без версий и телефона")
    parser.add_argument("--song-folder",type=Path,help="Обслужить только одну папку песни")
    parser.add_argument("--result-file",type=Path,help="Копия итогового JSON для вызывающей программы")
    args=parser.parse_args()
    with lock():
        from migrate_legacy import migrate
        migrate()
        return run(args)

def run(args):
    cfg=json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    root=Path(cfg["source_root"]).resolve()
    run_dir=DATA/"runs"/datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    run_dir.mkdir(parents=True)
    report={"root":str(root),"apply":args.apply,"mode":"pipeline","issues":[],"warnings":[],
            "missing":[],"stages":[],"planned_counts":{},"completed_counts":{}}
    def add(key, stage, reason, file=""):
        report[key].append({"stage":stage,"file":file,"reason":str(reason)})
    def rel(value):
        try:
            p=Path(value)
            if p.is_absolute():
                return p.resolve().relative_to(root).as_posix()
            return p.as_posix()
        except (ValueError,OSError):
            return ""
    def run_step(name, script, flags, kind, write=False):
        print("\n===",name,"===",flush=True)
        dest=run_dir/(kind+".json")
        t=time.monotonic()
        command=[sys.executable,str(MODULES/script),*flags,"--report-file",str(dest)]
        if args.apply and write:
            command.append("--apply")
        result=subprocess.run(command,cwd=MODULES)
        stage={"name":name,"exit_code":result.returncode,"seconds":round(time.monotonic()-t,1),"report":dest.name}
        report["stages"].append(stage)
        if not dest.is_file():
            add("issues",name,"Модуль не сформировал отчёт; дальнейшие зависимые операции остановлены")
            stage["status"]="failed"
            return False
        try:
            data=json.loads(dest.read_text(encoding="utf-8"))
            before=len(report["issues"])
            warn_before=len(report["warnings"])
            if kind=="versions":
                for item in data.get("plan",[]):
                    if item.get("status")=="review":
                        add("warnings",name,item.get("question","Нужен выбор версии"),rel(item.get("folder","")))
                    elif item.get("status")=="error":
                        add("issues",name,item.get("error","Ошибка версии"),rel(item.get("folder","")))
                for item in data.get("errors",[]):
                    add("issues",name,item)
                stage["summary"]={"Папок":data.get("folders",0),"Изменений по плану":data.get("pending_files",0),"Записано":data.get("written_files",0)}
            elif kind in {"audit","lyrics","archive"}:
                for key in ("issues","warnings"):
                    report[key].extend({**item,"stage":name} for item in data.get(key,[]))
                report["missing"].extend(data.get("missing",[]))
                stage["summary"]=data.get("planned_counts",{"Проверено MP3":data.get("checked",0)})
                stage["completed_counts"]=data.get("completed_counts",{})
            elif kind=="phone":
                for item in data.get("errors",[]):
                    add("issues",name,item)
                stage["summary"]=data.get("actions",{})
            if result.returncode and len(report["issues"])==before:
                add("issues",name,"Ненулевой код завершения: "+str(result.returncode))
            stage["status"]="partial" if len(report["issues"])>before or result.returncode else ("review" if len(report["warnings"])>warn_before else "ok")
            print("Этап завершён:",stage["status"],flush=True)
            return result.returncode==0
        except Exception as exc:
            add("issues",name,"Ошибка чтения отчёта: "+str(exc))
            stage["status"]="failed"
            return False
    appcfg=json.loads((HERE.parents[1]/"config.json").read_text(encoding="utf-8-sig"))
    if not root.is_dir() or root!=Path(appcfg["paths"]["library_root"]).resolve():
        add("issues","Предварительная проверка","Корень недоступен или отличается в двух конфигурациях")
    else:
        if args.song_folder:
            scope_flags=["--song-folder",str(args.song_folder)]
            audit_ok=run_step("Встроенная лирика","check_lyrics.py",["--source",str(root),"--config",str(CONFIG),*scope_flags],"audit",True)
            if audit_ok or not args.apply:
                run_step("Организация файлов и лирика","update_lyrics.py",["all","--source",str(root),"--no-html",*scope_flags],"lyrics",True)
        elif args.only_lyrics:
            run_step("Организация файлов и LRC","update_lyrics.py",["--source",str(root),"--no-html"],"lyrics",True)
        else:
            from organize_categories import plan as category_plan, execute as category_execute
            category_name = "Распределение папок по категориям"
            rows = category_plan(root, cfg, appcfg)
            planned = sum(row["status"] == "move" for row in rows)
            if args.apply:
                category_execute(root, rows)
            report["category_moves"] = rows
            for row in rows:
                if row["status"] in {"review", "error"}:
                    add("warnings" if row["status"] == "review" else "issues", category_name, row["reason"], rel(row["source"]))
            category_ok = not any(row["status"] == "error" for row in rows)
            report["stages"].append({"name":category_name, "status":"partial" if not category_ok else ("review" if any(row["status"] == "review" for row in rows) else "ok"), "summary":{"Папок проверено":len(rows),"Переносов по плану":planned,"Перемещено":sum(row["status"] == "moved" for row in rows)}})
            atomic(run_dir/"categories.json",json.dumps(rows,ensure_ascii=False,indent=2).encode("utf-8"))
            # Preview must not move files. The archive stage builds a plan; the
            # downstream LRC stage plans its own archive virtually in "all".
            archive_ok=run_step("Организация папок и плюсовок","update_lyrics.py",
                                ["archive","--source",str(root),"--no-html"],"archive",True)
            if args.apply and not archive_ok:
                report["stages"].append({"name":"Остальные модули","status":"skipped",
                                         "summary":{"Причина":"Не завершена организация папок"}})
            else:
                version_ok=run_step("Синхронизация версий","sync_versions.py",["--root",str(root),"--safe-only"],"versions",True)
                audit_ok=run_step("Встроенная лирика","check_lyrics.py",["--source",str(root),"--config",str(CONFIG)],"audit",True)
                lyrics_mode="update" if args.apply else "all"
                lyrics_ok=run_step("Создание и обновление LRC","update_lyrics.py",
                                   [lyrics_mode,"--source",str(root),"--no-html"],"lyrics",True)
                if not args.apply or (category_ok and archive_ok and version_ok and audit_ok and lyrics_ok):
                    run_step("Распределение для телефона","distribute_phone.py",["--config",str(CONFIG)],"phone",True)
                else:
                    report["stages"].append({"name":"Распределение для телефона","status":"skipped",
                                             "summary":{"Причина":"Ошибки исходного репертуара; копии не изменены"}})
    deduplicate_diagnostics(report)
    report["completed"]=not report["issues"]
    j=run_dir/"report.json"
    h=run_dir/"report.html"
    atomic(j,json.dumps(report,ensure_ascii=False,indent=2).encode("utf-8"))
    atomic(h,render_report(report,j).encode("utf-8"))
    if args.result_file:
        atomic(args.result_file,json.dumps({**report,"html_report":str(h)},ensure_ascii=False,indent=2).encode("utf-8"))
    print("\nОбщий HTML-отчёт:",h)
    if args.open_report:
        try:
            if not open_chrome(h):
                print("Chrome не найден; HTML-отчёт сохранён:", h)
        except OSError as exc:
            print("Не удалось открыть отчёт в Chrome:", exc)
    return int(bool(report["issues"]))

if __name__=="__main__":
    try:
        raise SystemExit(main())
    except (OSError,ValueError,KeyError) as exc:
        print("Обслуживание не запущено:",exc,file=sys.stderr)
        raise SystemExit(1)
