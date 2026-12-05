"""Read-only audit of Directus activity; no credentials or revision payloads exported."""
import csv
import datetime as dt
from collections import Counter

from sync import Directus, new_dir, write_json


def summarize(rows):
    months, users, collections, actions = Counter(), Counter(), Counter(), Counter()
    by_month_user = Counter()
    stamps = []
    for row in rows:
        user = row.get("user") or "(system/deleted)"
        stamp = dt.datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Activity timestamp has no timezone")
        stamp = stamp.astimezone(dt.timezone.utc)
        month = stamp.strftime("%Y-%m")
        stamps.append(stamp)
        months[month] += 1
        users[user] += 1
        collections[row.get("collection") or "(none)"] += 1
        actions[row.get("action") or "(none)"] += 1
        by_month_user[(month, user)] += 1
    stamps.sort()
    gaps = sorted(zip(stamps, stamps[1:]), key=lambda pair: pair[1]-pair[0], reverse=True)
    if stamps:
        month = stamps[0].date().replace(day=1)
        end = stamps[-1].date().replace(day=1)
        while month <= end:
            months.setdefault(month.strftime("%Y-%m"), 0)
            month = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return {
        "events": len(rows),
        "first": stamps[0].isoformat() if stamps else None,
        "last": stamps[-1].isoformat() if stamps else None,
        "months_utc": dict(sorted(months.items())),
        "by_user": dict(users.most_common()),
        "by_collection": dict(collections.most_common()),
        "by_action": dict(actions.most_common()),
        "by_month_user": [{"month": m, "user": u, "events": n}
                          for (m, u), n in sorted(by_month_user.items())],
        "longest_gaps": [{"from": a.isoformat(), "to": b.isoformat(),
                          "days": round((b-a).total_seconds()/86400, 3)}
                         for a, b in gaps[:20]],
    }


def run(args):
    api = Directus()
    out = new_dir(args.out)
    manifest = {"complete": False, "errors": {}}
    write_json(out / "manifest.json", manifest)
    fields = "id,action,user,timestamp,collection,item"
    try:
        rows = list(api.rows("/activity", fields=fields))
        write_json(out / "activity.json", rows)
        summary = summarize(rows)
        write_json(out / "summary.json", summary)
        with (out / "monthly.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["month_utc", "events"])
            writer.writerows(summary["months_utc"].items())
        manifest["events"] = len(rows)
        print("Activity records:", len(rows))
        print("First:", summary["first"], "Last:", summary["last"])
        print("Longest gaps:", summary["longest_gaps"][:3])
    except Exception as exc:
        manifest["errors"]["activity"] = str(exc)
    if args.users:
        try:
            users = list(api.rows("/users", fields="id,first_name,last_name,role,status,last_access"))
            write_json(out / "users.json", users)
            manifest["users"] = len(users)
        except Exception as exc:
            manifest["errors"]["users"] = str(exc)
    manifest["complete"] = not manifest["errors"]
    write_json(out / "manifest.json", manifest)
    if manifest["errors"]:
        print(manifest["errors"])
    return 0 if manifest["complete"] else 1
