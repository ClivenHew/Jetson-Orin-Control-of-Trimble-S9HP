#Turn the program's variables into the status message the dashboard shows.
import time

import calculateResection
import s9Settings

initSteps = ("serial", "handshake", "auth", "challenge", "init", "stream")


def init_progress(connectionState, lastStep, failed):
    """Which of the six start-up steps are done: ok, pending (trying now), fail or None."""
    done = initSteps.index(lastStep) + 1 if lastStep in initSteps else 0
    progress = {step: ("ok" if position < done else None) for position, step in enumerate(initSteps)}
    if done < len(initSteps) and connectionState != "disconnected":
        progress[initSteps[done]] = "fail" if failed else "pending"
    return progress


def build_status(connection, status, currentAngles, turnTotalStation, searchWindow, correctionValues, resection):
    connected = connection["state"] == "connected"
    lastStep = status["initStep"]
    streamTime = status["lastStreamTime"]
    if connected and streamTime is not None:
        lastStep = "stream"

    if status["searchState"]:
        search = "searching"
    elif status["prismLocked"]:
        search = "locked"
    elif status["searchFailed"]:
        search = "not_found"
    else:
        search = "idle"

    hasAngles = connected and currentAngles["horizontalAngle"] is not None
    windowSet = searchWindow["xAxis"] and searchWindow["yAxis"]

    return {
        "state": connection["state"],
        "message": connection["message"],
        "busy": connection["busy"],
        "host": "rosmaster",
        "link": "bluetooth",
        "port": connection["port"] or "",
        "device": {"name": s9Settings.s9Name, "address": s9Settings.s9Address},
        "init": init_progress(connection["state"], lastStep, connection["failed"]),
        "stream_age": None if streamTime is None else round(time.monotonic() - streamTime, 2),
        "ha": currentAngles["horizontalAngle"] if hasAngles else None,
        "va": currentAngles["verticalAngle"] if hasAngles else None,
        "sd": currentAngles["slopeDistance"] if hasAngles else None,
        "sighting": currentAngles["sighting"] if hasAngles else None,
        "trunnion": currentAngles["trunnion"] if hasAngles else None,
        "ha_adj": currentAngles["horizontalAngleAdjustment"],
        "face": 2 if currentAngles["face"] == "Face 2" else 1,
        "motion": "moving" if turnTotalStation["inMovement"] == 0x04 else "still",
        "search": search,
        "prism_locked": status["prismLocked"],
        "tilt_comp": status["tiltCompensator"],
        "laser": status["laserPointer"],
        "target": status["targetType"],
        "target_id": status["targetID"] if status["targetType"] == "Active Prism" else None,
        "search_window": {"x": searchWindow["xAxis"], "y": searchWindow["yAxis"]} if windowSet else None,
        "corrections": {
            "optical_coll_ha": correctionValues["opticalCollimationHorizontalAngle"],
            "optical_coll_va": correctionValues["opticalCollimationVerticalAngle"],
            "tracker_coll_ha": correctionValues["trackerCollimationHorizontalAngle"],
            "tracker_coll_va": correctionValues["trackerCollimationVerticalAngle"],
            "trunnion_axis": correctionValues["trunnionAxis"],
            "carrier_wavelength": correctionValues["carrierWavelength"],
            "refractive_index": correctionValues["refractiveIndex"],
            "pressure": correctionValues["atmosphericPressure"],
        },
        "resection": resection,
        "resection_settings": {
            "passive_pc": calculateResection.passivePrismConstant,
            "active_pc": calculateResection.activePrismConstant,
            "temperature": calculateResection.temperature,
            "k": calculateResection.refractionCoefficient,
            "curvature": calculateResection.useCurvature,
            "refraction": calculateResection.useRefraction,
        },
    }
