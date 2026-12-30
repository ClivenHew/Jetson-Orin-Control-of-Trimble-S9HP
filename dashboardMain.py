#S9 HP control for the web dashboard.
#
#Same state machine and same menu numbers as main.py, but the commands come from the
#dashboard (webLink.py). It starts with the Jetson and then only waits. It does not touch
#the S9 until Connect is pressed on the dashboard. Then it connects by Bluetooth address,
#logs in, retries what fails, and connects again if the link drops, until Disconnect.
#
#Only one program can use the S9 at a time. To use main.py, first run:
#    sudo systemctl stop s9-dashboard
import math
import queue
import signal
import threading
import time

import s9Settings
from autoConnect import auto_connect, close_link, link_alive, link_port
from BluetoothInit import bluetooth_init_trimble
from backgroundStream import capture_stream
from changeFace import change_face
from dashboardResection import calculate_for_dashboard, measurement_rows
from dashboardStatus import build_status
from disableLaserPointer import disable_laser_pointer
from disableTiltCompensator import disable_tilt_compensator
from enableLaserPointer import enable_laser_pointer
from enableSearchLock import enable_search_lock
from enableTiltCompensator import enable_tilt_compensator
from getMeasurements import get_measurements
from logData import log_data
from logMeasurements import log_measurements
from rollingLog import RollingLog
from saveMeasurement import save_measurement, wait_for_new_distance
from setHorizontalAngleAdjustment import set_ha_adjustment
from setSearchWindow import set_search_window
from setTargetDirectReflex import set_target_directReflex
from setTargetMultiTrackSearchLock import set_target_multiTrack_searchLock
from setTargetPrismAdvancedSearchLock import set_target_prismAdvanced_searchLock
from startSearch import start_search
from stopSearch import stop_search
from turnTotalStation import turn_total_station
from webLink import start_web_link

#Logout packets (same as main.py)
deviceLogouts = (
    b"\x13\x07\x00\x01\x02\x5B\x40\xC0",
    b"\x0B\x0C\x00\x00\xC9\x03\xC9\x39\x30\x00\x00\x00\xC0",
    b"\x0B\x0C\x00\x00\x02\x03\x02\x39\x30\x00\x00\x00\xC0",
)
stopPacket = b"\x13\x07\x00\x01\x02\x5B\x40\xC0"

status = {
    "trimbleConnection": False,
    "tiltCompensator": False,
    "prismLocked": False,
    "searchState": False,
    "searchFailed": False,
    "laserPointer": False,
    "backgroundStreamEnabled": False,
    "targetType": None,
    "targetID": None,
    "initStep": None,            #last start-up step that worked
    "lastReceiveTime": None,     #last time any data arrived
    "lastStreamTime": None       #last time angles arrived
}

currentAngles = {
    "horizontalAngle": None,
    "verticalAngle": None,
    "horizontalAngleAdjustment": None,
    "sighting": None,
    "trunnion": None,
    "slopeDistance": None,
    "face": "Face 1"
}

turnTotalStation = {
    "newHorizontalAngle": None,
    "newVerticalAngle": None,
    "newFace": None,
    "inMovement": None
}

searchWindow = {"xAxis": 0, "yAxis": 0}

correctionValues = {
    "opticalCollimationHorizontalAngle": None,
    "opticalCollimationVerticalAngle": None,
    "trackerCollimationHorizontalAngle": None,
    "trackerCollimationVerticalAngle": None,
    "trunnionAxis": None,
    "carrierWavelength": None,
    "refractiveIndex": None,
    "atmosphericPressure": None
}

#What the dashboard is told about the connection
connection = {
    "state": "disconnected",     #connecting, connected or disconnected
    "message": "Not connected. Press Connect to use the S9.",
    "busy": None,                #number of the command being carried out
    "failed": False,             #the start-up step after initStep did not work
    "port": None
}

commandNames = {
    "100": "Enable tilt compensator", "110": "Disable tilt compensator",
    "120": "Set target: Direct Reflex", "130": "Enable laser pointer",
    "140": "Disable laser pointer", "150": "Set search window",
    "160": "Set target: PrismAdvanced", "170": "Set target: MultiTrack",
    "180": "Search", "190": "Measure", "200": "Set horizontal angle",
    "300": "Turn", "310": "Change face", "900": "Print readings", "999": "Restart connection", "stop": "Stop search"
}

wanted = threading.Event()       #set by Connect, cleared by Disconnect (1000); starts cleared
stopRequested = threading.Event()
searchPhase = threading.Event()  #set while start_search is waiting for the prism
commandLock = threading.Lock()
commands = queue.Queue()
lastResection = None


# ------------------------------------------------------------ messages from the dashboard
def on_command(message, reply):
    """Runs in the network thread. Hands instrument commands to the control loop below."""
    global lastResection
    case = str(message.get("case"))

    def answer(ok, text, data=None):
        reply({"type": "result", "id": message.get("id"), "case": case,
               "ok": ok, "message": text, "data": data})

    try:
        if case == "connect":
            wanted.set()
            answer(True, "Connecting to the S9.")

        elif case == "1000":
            wanted.clear()
            with commandLock:
                if connection["state"] == "connecting":
                    connection["message"] = "Stopping the connection attempt"
            answer(True, "Disconnecting from the S9.")

        elif case == "400":
            result = calculate_for_dashboard(str(message.get("date") or ""), int(message["op"]),
                                             int(message["xp"]), int(message["p3"]), correctionValues)
            lastResection = result
            answer(True, "Total station coordinates calculated.", result)

        elif case == "stop" and connection["busy"] is not None:
            threading.Thread(target=interrupt_command, args=(answer,), daemon=True).start()

        elif case in commandNames:
            check_values(case, message)
            with commandLock:
                if connection["state"] != "connected":
                    answer(False, "The S9 is not connected. Press Connect first." if connection["state"] == "disconnected"
                           else f"The S9 is still connecting. {connection['message']}")
                elif connection["busy"] is not None:
                    answer(False, f"The S9 is busy: {commandNames[connection['busy']]}. Try again when it has finished.")
                else:
                    stopRequested.clear()
                    connection["busy"] = case
                    commands.put((case, message, answer))

        else:
            answer(False, f"Unknown command {case}.")

    except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        answer(False, str(error) if isinstance(error, ValueError) else f"Missing or wrong value: {error}")


def check_values(case, message):
    """Refuse values the instrument should never get. Runs before the command is accepted."""
    def number(name):
        value = float(message[name])
        if not math.isfinite(value):
            raise ValueError(f"'{name}' is not a number.")
        return value

    if case == "150" and not (2 < number("x") <= 360 and 2 < number("y") <= 360):
        raise ValueError("The search window must be more than 2 degrees and at most 360 degrees, for both HA and VA.")
    if case == "170" and not 1 <= int(message["targetID"]) <= 8:
        raise ValueError("Prism ID must be from 1 to 8.")
    if case == "200" and not 0 <= number("deg") < 360:
        raise ValueError("The horizontal angle must be from 0 to less than 360 degrees.")
    if case == "300":
        for name in ("ha", "va"):
            if not 0 <= number(name) < 360:
                raise ValueError("Angles must be from 0 to less than 360 degrees.")


def interrupt_command(answer):
    """Stop pressed while a command is running."""
    case = connection["busy"]

    if case == "180":
        #start_search gives up as soon as searchFailed is set; case 180 then cancels the search
        #in the S9. The stream can clear the flag again, so set it until start_search has returned.
        stopRequested.set()
        deadline = time.monotonic() + 30
        while connection["busy"] == case and time.monotonic() < deadline:
            if searchPhase.is_set():
                status["searchFailed"] = True
            time.sleep(0.01)
        done = connection["busy"] != case
        answer(done, "Search cancelled." if done else "The S9 has not confirmed that the search stopped.")

    elif case in ("300", "310"):
        #The stream is switched off until the S9 has accepted the move; wait for that first.
        stopRequested.set()
        deadline = time.monotonic() + 10
        while connection["busy"] == case and time.monotonic() < deadline:
            if status["backgroundStreamEnabled"] and activeSerial is not None:
                try:
                    activeSerial.write(stopPacket)
                    activeSerial.flush()
                    answer(True, "Stop sent to the S9. Check that it has stopped moving.")
                except Exception as error:
                    answer(False, f"Stop could not be sent: {error}")
                return
            time.sleep(0.01)
        answer(connection["busy"] != case, "The movement had already finished."
               if connection["busy"] != case else "Stop could not be sent.")

    elif case is None:
        answer(True, "Nothing was running.")

    else:
        answer(False, f"The S9 is busy: {commandNames[case]}. Try Stop again in a moment.")


def current_status():
    return build_status(connection, status, currentAngles, turnTotalStation,
                        searchWindow, correctionValues, lastResection)


# ------------------------------------------------------------ connection helpers
def show(state, message, failed=False):
    """Tell the dashboard and the service log what is going on."""
    if (state, message) != (connection["state"], connection["message"]):
        print(f"[S9] {message}")
    with commandLock:
        connection.update(state=state, message=message, failed=failed, port=link_port())


def reset_values():
    status.update(trimbleConnection=False, tiltCompensator=False, prismLocked=False, searchState=False,
                  searchFailed=False, laserPointer=False, backgroundStreamEnabled=False,
                  targetType=None, targetID=None, initStep=None, lastReceiveTime=None, lastStreamTime=None)
    currentAngles.update(horizontalAngle=None, verticalAngle=None, horizontalAngleAdjustment=None,
                         sighting=None, trunnion=None, slopeDistance=None, face="Face 1")
    turnTotalStation.update(newHorizontalAngle=None, newVerticalAngle=None, newFace=None, inMovement=None)
    searchWindow.update(xAxis=0, yAxis=0)


def log_out():
    if activeSerial is None:
        return
    try:
        for packet in deviceLogouts:
            activeSerial.write(packet)
            activeSerial.flush()
            time.sleep(0.05)
    except Exception as error:
        print(f"[S9] Logout not sent: {error}")


def refuse_waiting_commands():
    """A command must never run later than the person expects, for example after a reconnection."""
    while True:
        try:
            _, _, answer = commands.get_nowait()
        except queue.Empty:
            break
        answer(False, "The connection to the S9 was interrupted before the command was sent.")
    connection["busy"] = None


def close_session():
    """Stop the stream, close the port, release the Bluetooth link and refuse waiting commands."""
    global activeSerial, streamStopEvent, streamThread
    status["trimbleConnection"] = False

    if streamStopEvent is not None:
        streamStopEvent.set()
        streamThread.join(timeout=2)
    close_link(activeSerial)
    activeSerial = streamStopEvent = streamThread = None
    reset_values()

    refuse_waiting_commands()


def link_problem():
    """Return why the link counts as lost, or None when it is fine."""
    if not link_alive():
        return "The Bluetooth link to the S9 dropped."
    if time.monotonic() - (status["lastReceiveTime"] or 0) > s9Settings.silenceLimit:
        return f"No data from the S9 for {s9Settings.silenceLimit} seconds."
    return None


def wait_while_wanted(seconds):
    deadline = time.monotonic() + seconds
    while wanted.is_set() and time.monotonic() < deadline:
        time.sleep(0.2)


def stop_on_signal(signalNumber, frame):
    raise SystemExit


# ------------------------------------------------------------ control loop
activeSerial = None
streamStopEvent = None
streamThread = None


def main():
    global activeSerial, streamStopEvent, streamThread

    signal.signal(signal.SIGTERM, stop_on_signal)
    s9Settings.measurementFolder.mkdir(parents=True, exist_ok=True)
    logFile = RollingLog(s9Settings.dataFolder, s9Settings.logSizeLimit, s9Settings.logFilesKept)
    start_web_link(on_command, current_status, measurement_rows)

    state = "closed"
    connectAttempt = 0
    failedAttempts = 0
    loginAttempt = 0
    command = None
    answer = None

    def finish(ok, text, data=None):
        """End the command: answer the dashboard and accept the next one."""
        nonlocal answer
        print(f"\n[{command.get('case')}] {text}")
        log_data(text, logFile)
        #Data was read by the command itself, so start counting silence from now
        status["lastReceiveTime"] = time.monotonic()
        connection["busy"] = None
        answer(ok, text, data)
        answer = None

    def simple(function, done, failed):
        ok = function(trimbleSerial=activeSerial, logFile=logFile, status=status)
        finish(ok is True, done if ok else failed)
        return "10"

    try:
        while True:
            try:
                match state:
                    #Leave the S9 alone until Connect is pressed on the dashboard
                    case "closed":
                        show("disconnected", "Not connected. Press Connect to use the S9.")
                        wanted.wait()
                        failedAttempts = 0
                        state = "1"

                    #Open the Bluetooth link
                    case "1":
                        if not wanted.is_set():
                            state = "closed"
                            continue

                        #After a dropout the page keeps showing why it is connecting again
                        if connection["state"] == "disconnected":
                            show("connecting", "Opening the Bluetooth link to the S9")
                        activeSerial, reason = auto_connect(connectAttempt)
                        connectAttempt += 1

                        if activeSerial is None:
                            failedAttempts += 1
                            delay = min(s9Settings.shortestRetryDelay * 2 ** min(failedAttempts - 1, 10),
                                        s9Settings.longestRetryDelay)
                            show("connecting", f"{reason} Trying again automatically.", failed=True)
                            wait_while_wanted(delay)
                            continue

                        failedAttempts = 0
                        loginAttempt = 0
                        status["initStep"] = "serial"
                        streamStopEvent = threading.Event()
                        streamThread = threading.Thread(
                            target=capture_stream,
                            args=(activeSerial, logFile, streamStopEvent, status,
                                  currentAngles, turnTotalStation, correctionValues),
                            daemon=True
                        )
                        streamThread.start()
                        state = "0"

                    #Log in to the S9
                    case "0":
                        loginAttempt += 1
                        show("connecting", f"Logging in to the S9 (attempt {loginAttempt} of {s9Settings.loginAttempts})")
                        outcome = bluetooth_init_trimble(
                            status=status, logFile=logFile, currentAngles=currentAngles,
                            turnTotalStation=turnTotalStation, searchWindow=searchWindow,
                            correctionValues=correctionValues, trimbleSerial=activeSerial)

                        if outcome == True and status["trimbleConnection"] == True:
                            status["lastReceiveTime"] = time.monotonic()
                            status["backgroundStreamEnabled"] = True
                            show("connected", "Connected to the S9")
                            log_data("Initialization successful", logFile)
                            state = "10"

                        elif loginAttempt < s9Settings.loginAttempts and link_alive() and wanted.is_set():
                            #The first login after a new link often fails; main.py also restarts here
                            log_data("Initialization failed", logFile)
                            show("connecting", "Login failed. Trying again automatically.", failed=True)
                            wait_while_wanted(5)
                            log_out()
                            reset_values()
                            status["initStep"] = "serial"

                        else:
                            show("connecting", "Login failed. Making a new Bluetooth link.", failed=True)
                            log_out()
                            close_session()
                            wait_while_wanted(s9Settings.shortestRetryDelay)
                            state = "1"

                    #Wait for a command from the dashboard
                    case "10":
                        status["backgroundStreamEnabled"] = True

                        if not wanted.is_set():
                            show("disconnected", "Disconnecting from the S9")
                            log_out()
                            close_session()
                            state = "closed"
                            continue

                        problem = link_problem()
                        if problem:
                            show("connecting", f"{problem} Connecting again automatically.")
                            log_data(problem, logFile)
                            close_session()
                            state = "1"
                            continue

                        try:
                            state, command, answer = commands.get(timeout=0.5)
                        except queue.Empty:
                            pass

                    #Tilt compensator
                    case "100":
                        state = simple(enable_tilt_compensator, "Tilt compensator enabled.",
                                       "Failed to enable tilt compensator.")

                    case "110":
                        state = simple(disable_tilt_compensator, "Tilt compensator disabled.",
                                       "Failed to disable tilt compensator.")

                    #Set Target: Direct Reflex
                    case "120":
                        state = simple(set_target_directReflex, "Target set to Direct Reflex.",
                                       "Failed to set target to Direct Reflex.")

                    #Laser pointer
                    case "130":
                        if status["targetType"] != "Direct Reflex":
                            finish(False, "Laser pointer can only be enabled when target is set to Direct Reflex.")
                            state = "10"
                        else:
                            state = simple(enable_laser_pointer, "Laser pointer enabled.",
                                           "Failed to enable laser pointer.")

                    case "140":
                        state = simple(disable_laser_pointer, "Laser pointer disabled.",
                                       "Failed to disable laser pointer.")

                    #Set Search Window
                    case "150":
                        if currentAngles["horizontalAngle"] is None or currentAngles["verticalAngle"] is None:
                            finish(False, "No angles received from the S9 yet.")
                        else:
                            previous = dict(searchWindow)
                            searchWindow.update(xAxis=float(command["x"]), yAxis=float(command["y"]))
                            outcome = set_search_window(
                                trimbleSerial=activeSerial, logFile=logFile, currentAngles=currentAngles,
                                searchWindow=searchWindow, status=status)
                            if not outcome:
                                searchWindow.update(previous)
                            finish(outcome is True, "Search window set." if outcome else "Failed to set search window.")
                        state = "10"

                    #Set Target: PrismAdvanced
                    case "160":
                        state = simple(set_target_prismAdvanced_searchLock, "Target set to PrismAdvanced with SearchLock.",
                                       "Failed to set target to PrismAdvanced.")

                    #Set Target: MultiTrack with Prism ID
                    case "170":
                        outcome = set_target_multiTrack_searchLock(
                            trimbleSerial=activeSerial, logFile=logFile, status=status,
                            targetID=int(command["targetID"]))
                        finish(outcome is True, f"Target set to MultiTrack, prism ID {command['targetID']}."
                               if outcome else "Failed to set target to MultiTrack.")
                        state = "10"

                    #Stop an earlier search (180), enable search (183), start search (185)
                    case "180":
                        state = "10"
                        if searchWindow["xAxis"] < 2 or searchWindow["yAxis"] < 2:
                            finish(False, "Set the search window first (150).")
                            continue

                        if not stop_search(trimbleSerial=activeSerial, logFile=logFile, status=status):
                            finish(False, "Failed to stop current active prism lock.")
                            continue
                        status["prismLocked"] = False
                        status["searchState"] = False
                        time.sleep(1.5)

                        if not enable_search_lock(trimbleSerial=activeSerial, logFile=logFile, status=status):
                            finish(False, "Failed to enable target search.")
                            continue
                        time.sleep(1.5)

                        if stopRequested.is_set():
                            finish(False, "Search cancelled.")
                            continue

                        searchPhase.set()
                        try:
                            outcome = start_search(trimbleSerial=activeSerial, logFile=logFile, status=status)
                        finally:
                            searchPhase.clear()

                        if outcome:
                            finish(True, "Prism locked on.")
                            continue

                        cancelled = stopRequested.is_set()
                        if stop_search(trimbleSerial=activeSerial, logFile=logFile, status=status):
                            status["prismLocked"] = False
                            status["searchState"] = False
                            status["searchFailed"] = not cancelled
                            finish(False, "Search cancelled." if cancelled else "Prism not found. Search cancelled.")
                        else:
                            finish(False, "Failed to cancel the search. Restarting the connection.")
                            state = "restart"

                    #Stop pressed with no command running: also releases a locked prism
                    case "stop":
                        outcome = stop_search(trimbleSerial=activeSerial, logFile=logFile, status=status)
                        if outcome:
                            status["prismLocked"] = False
                            status["searchState"] = False
                        finish(outcome is True, "Search and prism lock stopped." if outcome else "Failed to stop.")
                        state = "10"

                    #Get angle and distance measurements and save them
                    case "190":
                        state = "10"
                        if status["targetType"] is None:
                            finish(False, "Set the target type first (120, 160 or 170).")
                            continue
                        previousDistance = currentAngles["slopeDistance"]
                        outcome = get_measurements(trimbleSerial=activeSerial, logFile=logFile, status=status)
                        if not outcome:
                            finish(False, "Measurement failed. The S9 did not find the target.")
                            continue

                        readings = wait_for_new_distance(currentAngles, status, previousDistance)
                        if readings is None:
                            finish(False, "Not saved: the S9 sent no new distance within 10 seconds. Measure again.")
                            continue
                        try:
                            index = save_measurement(readings, correctionValues, status)
                        except OSError as error:
                            finish(False, f"Measured, but the row could not be saved on the Jetson: {error}")
                            continue
                        finish(True, f"Measurement {index} saved.", {
                            "index": index, "ha": readings["horizontalAngle"],
                            "va": readings["verticalAngle"], "sd": readings["slopeDistance"]})

                    #Set desired horizontal angle
                    case "200":
                        if currentAngles["horizontalAngle"] is None or currentAngles["horizontalAngleAdjustment"] is None:
                            finish(False, "No angles received from the S9 yet.")
                        else:
                            outcome = set_ha_adjustment(
                                trimbleSerial=activeSerial, logFile=logFile, desiredHA=float(command["deg"]),
                                currentAngles=currentAngles, status=status)
                            finish(outcome is True, "Horizontal angle set." if outcome else "Failed to set horizontal angle.")
                        state = "10"

                    #Turn total station to target HA/VA
                    case "300":
                        state = "10"
                        if currentAngles["horizontalAngle"] is None or currentAngles["horizontalAngleAdjustment"] is None:
                            finish(False, "No angles received from the S9 yet.")
                            continue
                        turnTotalStation["newHorizontalAngle"] = float(command["ha"])
                        turnTotalStation["newVerticalAngle"] = float(command["va"])
                        outcome = turn_total_station(
                            trimbleSerial=activeSerial, logFile=logFile, turnTotalStation=turnTotalStation,
                            currentAngles=currentAngles, status=status)
                        turnTotalStation["newHorizontalAngle"] = None
                        turnTotalStation["newVerticalAngle"] = None
                        if outcome:
                            finish(True, "Turned to the requested angles.")
                        elif stopRequested.is_set():
                            finish(False, "Turn stopped from the dashboard.")
                        else:
                            finish(False, "The S9 did not reach the angles. Restarting the connection.")
                            state = "restart"

                    #Change Face
                    case "310":
                        state = "10"
                        outcome = change_face(
                            status=status, trimbleSerial=activeSerial, logFile=logFile,
                            turnTotalStation=turnTotalStation, currentAngles=currentAngles)
                        if outcome:
                            finish(True, f"Face changed. Now on {currentAngles['face']}.")
                        elif stopRequested.is_set():
                            finish(False, "Face change stopped from the dashboard.")
                        else:
                            finish(False, "Face change failed. Restarting the connection.")
                            state = "restart"

                    #Write all readings to the log
                    case "900":
                        if currentAngles["horizontalAngle"] is None or currentAngles["horizontalAngleAdjustment"] is None:
                            finish(False, "No angles received from the S9 yet.")
                        else:
                            log_measurements(currentAngles=currentAngles, correctionValues=correctionValues,
                                             searchWindow=searchWindow, status=status, logFile=logFile)
                            finish(True, "Readings written to the log on the Jetson.")
                        state = "10"

                    #Restart connection
                    case "999":
                        finish(True, "Restarting the connection to the S9.")
                        state = "restart"

                    #Log out and log in again on the same Bluetooth link
                    case "restart":
                        show("connecting", "Restarting the connection to the S9")
                        refuse_waiting_commands()
                        log_out()
                        reset_values()
                        status["initStep"] = "serial"
                        loginAttempt = 0
                        state = "0"

            except Exception as error:
                #Usually the serial port disappearing because the S9 was switched off or out of range
                print(f"\n[S9] {type(error).__name__}: {error}")
                show("connecting", "The connection to the S9 was lost. Connecting again automatically.", failed=True)
                if answer is not None:
                    connection["busy"] = None
                    answer(False, "The connection to the S9 was lost during the command.")
                    answer = None
                close_session()
                wait_while_wanted(s9Settings.shortestRetryDelay)
                state = "1"

    except (KeyboardInterrupt, SystemExit):
        print("\n[S9] Stopping")
    finally:
        log_out()
        close_session()
        logFile.close()


if __name__ == "__main__":
    main()
