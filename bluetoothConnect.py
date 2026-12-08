"""Bluetooth connection management for a Trimble total station.

This module owns Bluetooth device selection, RFCOMM discovery/binding,
serial-port opening, retry handling, and RFCOMM cleanup.  ``main.py`` only
needs to call ``connect_bluetooth_serial`` and use the returned
``serial.Serial`` object.

The connection uses the Linux BlueZ command-line tools ``bluetoothctl``,
``sdptool``, and ``rfcomm``.  ``rfcomm connect`` normally needs root
privileges, so either run the application as root or grant the application
user passwordless sudo access to the rfcomm executable only.
"""

import atexit
import os
import re
import subprocess
import time
import serial


DEFAULT_BAUD_RATE = 115200
DEFAULT_RFCOMM_MAX_ID = 9
MAC_ADDRESS_PATTERN = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")

_bluetooth_state = {
    "process": None,
    "rfcomm_id": None,
    "device_path": None,
}


def _rfcomm_command(*arguments):
    """Build an rfcomm command suitable for the current Linux user."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return ["rfcomm", *map(str, arguments)]
    return ["sudo", "-n", "rfcomm", *map(str, arguments)]


def release_rfcomm(rfcomm_id=0):
    """Release one local RFCOMM binding; cleanup errors are non-fatal."""
    try:
        subprocess.run(
            _rfcomm_command("release", rfcomm_id),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        pass


def stop_bluetooth(process, rfcomm_id=0):
    """Stop an rfcomm process and release its local RFCOMM binding."""
    if process is not None:
        try:
            process.terminate()
            process.wait(timeout=5)
        except Exception:
            try:
                process.kill()
                process.wait(timeout=2)
            except Exception:
                pass

    release_rfcomm(rfcomm_id)


def cleanup_bluetooth_state(bluetooth_state=None):
    """Close the RFCOMM link represented by a mutable state dictionary."""
    state = _bluetooth_state if bluetooth_state is None else bluetooth_state
    process = state.get("process")
    rfcomm_id = state.get("rfcomm_id")
    device_path = state.get("device_path")

    if process is not None or device_path is not None:
        print("\n[Bluetooth] Releasing connection...")
        stop_bluetooth(process, 0 if rfcomm_id is None else rfcomm_id)

    state["process"] = None
    state["rfcomm_id"] = None
    state["device_path"] = None


def register_bluetooth_cleanup(bluetooth_state=None):
    """Register automatic RFCOMM cleanup for normal interpreter shutdown."""
    state = _bluetooth_state if bluetooth_state is None else bluetooth_state
    atexit.register(cleanup_bluetooth_state, state)


def connect_bluetooth(
    mac_address,
    channel=1,
    rfcomm_id=0,
    max_retries=5,
    retry_delay=5,
    connect_timeout=15,
):
    """Create an RFCOMM link and return ``(process, device_path)``.

    The returned process must remain alive while the device is in use.
    ``(None, None)`` is returned after all attempts fail.
    """
    device_path = f"/dev/rfcomm{rfcomm_id}"

    for attempt in range(1, max_retries + 1):
        print(
            f"[Bluetooth] Connection attempt {attempt}/{max_retries} "
            f"to {mac_address} (channel {channel})..."
        )

        release_rfcomm(rfcomm_id)
        time.sleep(1)

        try:
            process = subprocess.Popen(
                _rfcomm_command("connect", rfcomm_id, mac_address, channel),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as error:
            print(f"[Bluetooth] Failed to launch rfcomm: {error}")
            if attempt < max_retries:
                time.sleep(retry_delay)
            continue

        try:
            deadline = time.monotonic() + connect_timeout
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    break
                if os.path.exists(device_path):
                    print(f"[Bluetooth] Connected: {device_path}")
                    return process, device_path
                time.sleep(0.5)
        except KeyboardInterrupt:
            stop_bluetooth(process, rfcomm_id)
            raise

        print(
            f"[Bluetooth] Attempt {attempt} failed or timed out waiting "
            f"for {device_path}."
        )

        try:
            if process.poll() is None:
                process.terminate()
            output, _ = process.communicate(timeout=2)
        except Exception:
            output = ""
            try:
                process.kill()
                process.wait(timeout=2)
            except Exception:
                pass

        if output and output.strip():
            print(f"[Bluetooth] rfcomm output: {output.strip()}")

        release_rfcomm(rfcomm_id)

        if attempt < max_retries:
            print(f"[Bluetooth] Retrying in {retry_delay} seconds...\n")
            time.sleep(retry_delay)

    print("[Bluetooth] All connection attempts failed.")
    return None, None


def connect_bluetooth_cycle_ids(
    mac_address,
    channel,
    free_ids,
    retries_per_id=2,
    retry_delay=3,
    connect_timeout=15,
):
    """Try each available RFCOMM id and return the first successful link."""
    for rfcomm_id in sorted(free_ids):
        print(f"\n[Bluetooth] Trying RFCOMM id {rfcomm_id}...")
        process, device_path = connect_bluetooth(
            mac_address=mac_address,
            channel=channel,
            rfcomm_id=rfcomm_id,
            max_retries=retries_per_id,
            retry_delay=retry_delay,
            connect_timeout=connect_timeout,
        )

        if process is not None:
            return process, device_path, rfcomm_id

        print(
            f"[Bluetooth] RFCOMM id {rfcomm_id} did not work; "
            "trying the next free id."
        )

    print("[Bluetooth] Exhausted all free RFCOMM ids.")
    return None, None, None


def is_bluetooth_alive(process, device_path):
    """Return whether both the RFCOMM process and device node are alive."""
    return (
        process is not None
        and process.poll() is None
        and bool(device_path)
        and os.path.exists(device_path)
    )


def get_paired_devices(timeout=5):
    """Return paired BlueZ devices as ``(MAC address, name)`` tuples."""
    commands = (
        ["bluetoothctl", "devices", "Paired"],
        ["bluetoothctl", "devices"],
    )

    for command in commands:
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            print("[Discovery] bluetoothctl not found; install BlueZ.")
            return []
        except subprocess.TimeoutExpired:
            continue

        if result.returncode != 0:
            continue

        devices = []
        for line in result.stdout.splitlines():
            match = re.match(
                r"Device\s+([0-9A-Fa-f:]{17})\s+(.*)", line.strip()
            )
            if match:
                devices.append((match.group(1).upper(), match.group(2)))

        if devices:
            return devices

    return []


def discover_channels(mac_address, service="SP", timeout=15):
    """Return RFCOMM/SPP channels advertised by a Bluetooth device."""
    try:
        result = subprocess.run(
            ["sdptool", "search", "--bdaddr", mac_address, service],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        print(
            "[Discovery] sdptool not found; install a BlueZ package that "
            "provides sdptool."
        )
        return []
    except subprocess.TimeoutExpired:
        print(f"[Discovery] Channel search timed out after {timeout}s.")
        return []

    return sorted(
        {int(match) for match in re.findall(r"Channel:\s*(\d+)", result.stdout)}
    )


def get_bound_rfcomm_ids(timeout=5):
    """Return the set of local RFCOMM ids that are currently bound."""
    try:
        result = subprocess.run(
            ["rfcomm"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return set()

    bound_ids = set()
    for line in result.stdout.splitlines():
        match = re.match(r"rfcomm(\d+):", line.strip())
        if match:
            bound_ids.add(int(match.group(1)))
    return bound_ids


def get_free_rfcomm_ids(max_id=DEFAULT_RFCOMM_MAX_ID):
    """Return the unbound RFCOMM ids in the inclusive range 0..max_id."""
    bound_ids = get_bound_rfcomm_ids()
    return [rfcomm_id for rfcomm_id in range(max_id + 1) if rfcomm_id not in bound_ids]


def _read_mac_address(prompt):
    while True:
        mac_address = input(prompt).strip().upper()
        if MAC_ADDRESS_PATTERN.fullmatch(mac_address):
            return mac_address
        print("Invalid Bluetooth MAC address. Example: 00:12:F3:21:50:78")


def select_bluetooth_target():
    """Interactively select a paired device and one advertised SPP channel."""
    while True:
        print("\n--- Bluetooth Connection Settings ---")
        print("Scanning for paired Bluetooth devices...")
        paired_devices = get_paired_devices()

        if paired_devices:
            print("\nPaired devices found:")
            for index, (mac_address, device_name) in enumerate(
                paired_devices, start=1
            ):
                print(f"  {index}: {device_name} [{mac_address}]")

            manual_option = len(paired_devices) + 1
            print(f"  {manual_option}: Enter a MAC address manually")

            while True:
                choice = input(
                    f"\nSelect a device [1-{manual_option}]: "
                ).strip()
                if choice.isdigit() and 1 <= int(choice) <= len(paired_devices):
                    selected_mac_address = paired_devices[int(choice) - 1][0]
                    break
                if choice.isdigit() and int(choice) == manual_option:
                    selected_mac_address = _read_mac_address(
                        "Enter Trimble Bluetooth MAC address: "
                    )
                    break
                print("Invalid device selection.")
        else:
            print(
                "No paired devices found (or bluetoothctl is unavailable)."
            )
            selected_mac_address = _read_mac_address(
                "Enter Trimble Bluetooth MAC address: "
            )

        print(
            "\nDiscovering available RFCOMM/SPP channels on "
            f"{selected_mac_address}..."
        )
        available_channels = discover_channels(selected_mac_address)

        if not available_channels:
            print("No RFCOMM/SPP channels were discovered.")
            print(
                "The selected device may be switched off, out of range, "
                "or not ready. Returning to connection type selection..."
            )
            return None, None

        print("Available channels found:")
        for index, channel in enumerate(available_channels, start=1):
            print(f"  {index}: Channel {channel}")

        while True:
            choice = input(
                f"Select a channel [1-{len(available_channels)}]: "
            ).strip()
            if choice.isdigit() and 1 <= int(choice) <= len(available_channels):
                return selected_mac_address, available_channels[int(choice) - 1]
            print("Invalid channel selection.")


def _open_bluetooth_serial_port(
    process,
    device_path,
    baud_rate,
):
    """Open the RFCOMM serial endpoint once and return it on success."""
    trimble_serial = None
    try:
        trimble_serial = serial.Serial()
        trimble_serial.port = device_path
        trimble_serial.baudrate = baud_rate
        trimble_serial.bytesize = serial.EIGHTBITS
        trimble_serial.parity = serial.PARITY_NONE
        trimble_serial.stopbits = serial.STOPBITS_ONE
        trimble_serial.rtscts = False
        trimble_serial.dsrdtr = False
        trimble_serial.xonxoff = False
        trimble_serial.timeout = 1
        trimble_serial.write_timeout = 2

        print("Opening serial port...")
        trimble_serial.open()
        print(f"{device_path} opened successfully.")
        return trimble_serial
    except Exception as error:
        print(f"Invalid serial port or port unavailable: {device_path}")
        print(f"Reason: {error}")

        if trimble_serial is not None:
            try:
                trimble_serial.close()
            except Exception:
                pass

        if not is_bluetooth_alive(process, device_path):
            print("[Bluetooth] Underlying Bluetooth connection dropped.")

        print(
            "Bluetooth serial connection failed. Returning to connection "
            "type selection.\n"
        )
        return None


def connect_bluetooth_serial(
    baud_rate=DEFAULT_BAUD_RATE,
    mac_address=None,
    channel=None,
    retry_delay=5,
    retries_per_rfcomm_id=1,
    connect_timeout=15,
    bluetooth_state=None,
):
    """Select, connect, and open the Trimble Bluetooth serial endpoint.

    ``mac_address`` and ``channel`` may both be supplied for a non-interactive
    connection.  If both are omitted, this function presents the device and
    channel menus.  The opened serial object is returned on success. ``None``
    is returned if setup fails or the user presses Ctrl+C, allowing ``main.py``
    to return to its connection-type menu.
    """
    if (mac_address is None) != (channel is None):
        raise ValueError("mac_address and channel must be supplied together")

    state = _bluetooth_state if bluetooth_state is None else bluetooth_state
    selected_mac_address = mac_address.upper() if mac_address else None
    selected_channel = int(channel) if channel is not None else None

    if selected_mac_address and not MAC_ADDRESS_PATTERN.fullmatch(selected_mac_address):
        raise ValueError(f"Invalid Bluetooth MAC address: {mac_address}")
    if selected_channel is not None and selected_channel < 1:
        raise ValueError("channel must be a positive integer")

    try:
        if selected_mac_address is None:
            selected_mac_address, selected_channel = select_bluetooth_target()
            if selected_mac_address is None:
                return None

        cleanup_bluetooth_state(state)
        bound_ids = get_bound_rfcomm_ids()
        free_ids = [
            rfcomm_id
            for rfcomm_id in range(DEFAULT_RFCOMM_MAX_ID + 1)
            if rfcomm_id not in bound_ids
        ]

        if bound_ids:
            print(f"\n[Bluetooth] In-use RFCOMM ids (skipped): {sorted(bound_ids)}")
        if not free_ids:
            print(
                "[Bluetooth] All RFCOMM ids 0-9 are in use. Returning to "
                "connection type selection.\n"
            )
            return None

        process, device_path, rfcomm_id = connect_bluetooth_cycle_ids(
            mac_address=selected_mac_address,
            channel=selected_channel,
            free_ids=free_ids,
            retries_per_id=retries_per_rfcomm_id,
            retry_delay=retry_delay,
            connect_timeout=connect_timeout,
        )

        if process is None:
            print(
                "[Bluetooth] Unable to connect using any available RFCOMM "
                "id. Returning to connection type selection.\n"
            )
            return None

        state["process"] = process
        state["rfcomm_id"] = rfcomm_id
        state["device_path"] = device_path

        trimble_serial = _open_bluetooth_serial_port(
            process=process,
            device_path=device_path,
            baud_rate=baud_rate,
        )
        if trimble_serial is None:
            cleanup_bluetooth_state(state)
            return None

        return trimble_serial
    except KeyboardInterrupt:
        print(
            "\nBluetooth connection cancelled. Returning to connection "
            "type selection."
        )
        cleanup_bluetooth_state(state)
        return None
    except Exception as error:
        print(f"\nBluetooth connection setup failed: {error}")
        cleanup_bluetooth_state(state)
        print("Returning to connection type selection.\n")
        return None


def disconnect_bluetooth(trimble_serial=None, bluetooth_state=None):
    """Close the serial object, stop rfcomm, and release its binding."""
    if trimble_serial is not None:
        try:
            trimble_serial.close()
        except Exception:
            pass
    cleanup_bluetooth_state(bluetooth_state)


register_bluetooth_cleanup()


__all__ = [
    "cleanup_bluetooth_state",
    "connect_bluetooth",
    "connect_bluetooth_cycle_ids",
    "connect_bluetooth_serial",
    "disconnect_bluetooth",
    "discover_channels",
    "get_bound_rfcomm_ids",
    "get_free_rfcomm_ids",
    "get_paired_devices",
    "is_bluetooth_alive",
    "register_bluetooth_cleanup",
    # Transitional compatibility: the current main.py obtains re through
    # ``from bluetoothConnect import *`` while its inline menu still exists.
    "re",
    "release_rfcomm",
    "select_bluetooth_target",
    "stop_bluetooth",
]


