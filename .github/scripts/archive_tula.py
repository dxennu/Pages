"""Archive completed months from the public Tula station monitor."""
import json
import time
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from update_tula import FIELDS, SOURCE, STATION, fetch_month


ARCHIVE = Path(__file__).resolve().parents[2] / "data" / "tula-archive.json"
YEARS_BACK = 50


def save_archive(path, checked, months):
    # One line per YYYY-MM keeps observations compact and changes easy to review.
    entries = []
    for period, rows in sorted(months.items()):
        values = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        entries.append(f'    {json.dumps(period)}: {values}')
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        out.write(f'{{\n  "station": "{STATION}",\n')
        out.write(f'  "source": "{SOURCE}?id={STATION}",\n')
        out.write(f'  "checked": {json.dumps(checked, sort_keys=True)},\n  "months": {{\n')
        out.write(",\n".join(entries))
        out.write("\n  }\n}\n")
    temporary = Path(out.name)
    temporary.chmod(0o644)
    temporary.replace(path)


def update_archive(today, path=ARCHIVE):
    path.parent.mkdir(exist_ok=True, parents=True)
    first_year = today.year - YEARS_BACK
    last_year = today.year - 1
    checked, months = {}, {}
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["station"] != STATION:
            raise ValueError(f"Unexpected station in {path}")
        checked = saved["checked"]
        months = {period: rows for period, rows in saved["months"].items() if first_year <= int(period[:4]) <= last_year}
    for offset in range(12):
        month = (today.month - 1 + offset) % 12 + 1
        key = f"{month:02}"
        next_year = first_year
        covered = checked.get(key)
        if covered and covered["from"] <= first_year:
            next_year = max(first_year, covered["through"] + 1)
        for year in range(next_year, last_year + 1):
            data = fetch_month(year, month, current_fallback=False)
            rows = [{field: day[field] for field in FIELDS} for day in data["days"]]
            period = f"{year}-{key}"
            if all(all(value is not None for value in row.values()) for row in rows):
                months[period] = rows
            elif year == last_year and month == 12 and today.month == 1:
                # The last observation of December can arrive after the first January poll.
                # Leave this month pending so the next successful poll can pick it up.
                continue
            else:
                months.pop(period, None)
            # Only a successfully read and validated table advances the checkpoint.
            checked[key] = {"from": first_year, "through": year}
            save_archive(path, checked, months)
            time.sleep(0.35)


if __name__ == "__main__":
    update_archive(datetime.now(ZoneInfo("Europe/Moscow")).date())
