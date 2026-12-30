#Save one measurement to S9 HP Measurements.txt, in the same format and with the same rule as
#save_measurement_to_file in the Windows program. Used by dashboardMain.py only, not by main.py.
import os
import time
from datetime import datetime

from calculateResection import measurementDirectory, measurementFilePath

header = ("Index,Timestamp,HA (deg),VA (deg),SD (m),HA Adjustment (deg),Face,Sighting (deg),"
          "Trunnion (deg),Target Type,Target ID,Carrier Wavelength,Refractive Index,Atmospheric Pressure\n")


def wait_for_new_distance(currentAngles, status, previousDistance, timeout=10.0):
    """Wait until the stream has sent the same new distance 3 times in a row.

    The stream keeps repeating the old distance for a moment, so a distance equal to the
    previous one is never accepted. Returns a copy of the readings, or None after the timeout.
    """
    deadline = time.monotonic() + timeout
    lastPacket = status["lastStreamTime"]
    lastValue = None
    count = 0

    while time.monotonic() < deadline:
        time.sleep(0.02)
        if status["lastStreamTime"] == lastPacket:
            continue
        lastPacket = status["lastStreamTime"]
        readings = dict(currentAngles)
        value = readings["slopeDistance"]

        if value is None or value == previousDistance:
            lastValue, count = None, 0
            continue
        count = count + 1 if value == lastValue else 1
        lastValue = value
        if count >= 3:
            return readings

    return None


def save_measurement(readings, correctionValues, status):
    """Add one row to the file and return its index."""
    os.makedirs(measurementDirectory, exist_ok=True)

    #Continue numbering from the last index in the file
    index = 1
    text = ""
    if os.path.isfile(measurementFilePath):
        with open(measurementFilePath, "r", encoding="utf-8", errors="replace") as measurementFile:
            text = measurementFile.read()
        for line in text.splitlines():
            firstField = line.split(",", 1)[0].strip()
            if firstField.isdigit():
                index = int(firstField) + 1

    def number(value):
        return "N.A" if value is None else f"{value:.13f}"

    targetID = status["targetID"] if status["targetType"] == "Active Prism" else None
    row = ",".join([
        str(index),
        datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
        number(readings["horizontalAngle"]),
        number(readings["verticalAngle"]),
        number(readings["slopeDistance"]),
        number(readings["horizontalAngleAdjustment"] or 0.0),
        readings["face"],
        number(readings["sighting"]),
        number(readings["trunnion"]),
        str(status["targetType"]),
        str(targetID),
        number(correctionValues["carrierWavelength"]),
        number(correctionValues["refractiveIndex"]),
        number(correctionValues["atmosphericPressure"]),
    ])

    with open(measurementFilePath, "a", encoding="utf-8") as measurementFile:
        if not text:
            measurementFile.write(header)
        elif not text.endswith("\n"):
            measurementFile.write("\n")
        measurementFile.write(row + "\n")

    return index
