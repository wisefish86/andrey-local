"""Consolidate identical file diagnostics without changing stage outcomes."""
def deduplicate_diagnostics(report):
    seen = {}
    for severity in ("issues", "warnings"):
        unique = []
        for item in report.get(severity, []):
            file = str(item.get("file") or "").replace("\\", "/").casefold()
            reason = str(item.get("reason") or "").strip()
            if not file or not reason:
                unique.append(item)
                continue
            key = (file, reason)
            if key not in seen:
                kept = dict(item)
                seen[key] = kept
                unique.append(kept)
            else:
                kept = seen[key]
                stages = list(kept.get("stages", []))
                for stage in (kept.get("stage"), item.get("stage")):
                    if stage and stage not in stages:
                        stages.append(stage)
                if stages:
                    kept["stages"] = stages
        report[severity] = unique
    return report
