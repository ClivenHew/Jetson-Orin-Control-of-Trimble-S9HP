#Menu 400 for the dashboard: reads S9 HP Measurements.txt and runs the same resection
#as calculateResection.py, with the date and the three rows chosen on the web page.
import os
import threading

import calculateResection

rowsShown = 300              #the web page gets the newest rows only

_lock = threading.Lock()
_cache = {"version": None, "rows": []}


def _optional_number(fields, position):
    try:
        return float(fields[position])
    except (IndexError, ValueError):
        return None


def measurement_rows():
    """Return (version, rows). The file is read again only when it has changed."""
    path = calculateResection.measurementFilePath
    try:
        info = os.stat(path)
        version = (info.st_mtime_ns, info.st_size)
    except OSError:
        return None, []

    with _lock:
        if version != _cache["version"]:
            rows = []
            with open(path, "r", encoding="utf-8", errors="replace") as measurementFile:
                for line in measurementFile:
                    fields = [field.strip() for field in line.strip().split(",")]
                    if len(fields) < 5 or not fields[0].isdigit():
                        continue
                    numbers = [_optional_number(fields, position) for position in range(14)]
                    if None in numbers[2:5]:
                        continue
                    rows.append({
                        "index": int(fields[0]), "time": fields[1],
                        "ha": numbers[2], "va": numbers[3], "sd": numbers[4],
                        "ha_adj": numbers[5],
                        "face": fields[6].replace("Face", "").strip() if len(fields) > 6 else None,
                        "sighting": numbers[7], "trunnion": numbers[8],
                        "target": fields[9] if len(fields) > 9 else "",
                        "target_id": fields[10] if len(fields) > 10 else "",
                        "pressure": numbers[13],
                    })
            _cache.update(version=version, rows=rows[-rowsShown:])
        return _cache["version"], _cache["rows"]


def calculate_for_dashboard(date, op, xp, p3, correctionValues):
    if not os.path.isfile(calculateResection.measurementFilePath):
        raise ValueError(f"Measurement file not found: {calculateResection.measurementFilePath}")
    if len({op, xp, p3}) < 3:
        raise ValueError("OP, XP and P3 must be three different measurements.")

    byIndex = {
        measurement["index"]: measurement
        for measurement in calculateResection.read_measurement_file(correctionValues)
        if not date or measurement["date"] == date
    }
    for index in (op, xp, p3):
        if index not in byIndex:
            raise ValueError(f"Measurement {index} was not found on {date}.")

    result = calculateResection.calculate_resection(byIndex[op], byIndex[xp], byIndex[p3])

    def point(name):
        return dict(zip("xyz", result[name]))

    distances = result["distances"]
    return {
        "date": date, "op": op, "xp_index": xp, "p3_index": p3,
        "station": point("totalStation"), "xp": point("prismXP"), "p3": point("prismP3"),
        "checks": {"op_xp": distances[0], "op_p3": distances[1], "xp_p3": distances[2],
                   "residuals": list(result["residuals"])},
    }
