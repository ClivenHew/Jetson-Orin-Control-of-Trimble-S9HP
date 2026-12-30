#Open the Bluetooth link to the S9 without asking for a device or channel.
#Uses the same functions as the menu (bluetoothConnect.py), with the address from s9Settings.py.
import s9Settings
from bluetoothConnect import (
    _open_bluetooth_serial_port,
    cleanup_bluetooth_state,
    connect_bluetooth,
    get_free_rfcomm_ids,
    is_bluetooth_alive,
    register_bluetooth_cleanup,
)

linkState = {"process": None, "rfcomm_id": None, "device_path": None}
register_bluetooth_cleanup(linkState)


def auto_connect(attempt):
    """Try once. Returns (serial port, None) or (None, reason).

    Each attempt uses the next free rfcomm number, because a number that has just
    failed can fail again (seen on 2026-12-30: rfcomm0 failed, rfcomm1 worked).
    """
    cleanup_bluetooth_state(linkState)
    freeIds = get_free_rfcomm_ids()

    if not freeIds:
        return None, "All Bluetooth serial numbers (rfcomm0 to rfcomm9) are in use on the Jetson."

    rfcommId = freeIds[attempt % len(freeIds)]
    process, devicePath = connect_bluetooth(
        mac_address=s9Settings.s9Address,
        channel=s9Settings.s9Channel,
        rfcomm_id=rfcommId,
        max_retries=1,
    )

    if process is None:
        return None, "The S9 did not answer over Bluetooth. Check that it is switched on and in range."

    linkState.update(process=process, rfcomm_id=rfcommId, device_path=devicePath)
    trimbleSerial = _open_bluetooth_serial_port(process, devicePath, s9Settings.s9BaudRate)

    if trimbleSerial is None:
        cleanup_bluetooth_state(linkState)
        return None, f"Bluetooth connected, but {devicePath} could not be opened."

    return trimbleSerial, None


def link_alive():
    return is_bluetooth_alive(linkState["process"], linkState["device_path"])


def link_port():
    return linkState["device_path"]


def close_link(trimbleSerial):
    if trimbleSerial is not None:
        try:
            trimbleSerial.close()
        except Exception:
            pass
    cleanup_bluetooth_state(linkState)
