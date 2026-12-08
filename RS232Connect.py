"""RS232 connection management for a Trimble total station.

This module owns serial-port discovery, interactive selection, 115200 8N1
configuration, opening, and retry handling.  ``main.py`` only needs to call
``connect_rs232_serial`` and use the returned ``serial.Serial`` object.
"""

import serial
import serial.tools.list_ports


DEFAULT_BAUD_RATE = 115200


def get_rs232_ports():
    """Return detected ports that have a meaningful description."""
    detected_ports = serial.tools.list_ports.comports()
    return [
        port
        for port in detected_ports
        if str(port.description or "").strip().casefold() not in {"", "n/a"}
    ]


def select_rs232_device():
    """Interactively select a detected port or enter a Linux device path."""
    print("\n--- RS232 Connection Settings ---")
    print("Scanning for available serial ports...")
    detected_ports = get_rs232_ports()

    if detected_ports:
        print("\nDetected serial ports:")
        for index, port in enumerate(detected_ports, start=1):
            print(f"  {index}: {port.device} [{port.description}]")

        manual_option = len(detected_ports) + 1
        print(f"  {manual_option}: Enter a device path manually")

        while True:
            choice = input(
                f"\nSelect a port [1-{manual_option}]: "
            ).strip()
            if choice.isdigit() and 1 <= int(choice) <= len(detected_ports):
                return detected_ports[int(choice) - 1].device
            if choice.isdigit() and int(choice) == manual_option:
                device_path = input(
                    "Enter serial device path (e.g. /dev/ttyUSB0): "
                ).strip()
                if device_path:
                    return device_path
                print("The device path cannot be empty.")
                continue
            print("Invalid port selection.")

    print(
        "No serial ports detected. Check that the adapter is plugged in, "
        "or enter a device path manually."
    )
    while True:
        device_path = input(
            "Enter serial device path (e.g. /dev/ttyUSB0): "
        ).strip()
        if device_path:
            return device_path
        print("The device path cannot be empty.")


def open_rs232_port(device_path, baud_rate=DEFAULT_BAUD_RATE):
    """Configure and open one direct RS232 serial port."""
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

    try:
        print("Opening serial port...")
        trimble_serial.open()
    except Exception:
        try:
            trimble_serial.close()
        except Exception:
            pass
        raise

    print(f"{device_path} opened successfully.")
    return trimble_serial


def connect_rs232_serial(
    baud_rate=DEFAULT_BAUD_RATE,
    device_path=None,
    retry_delay=5,
):
    """Select, configure, and open the Trimble RS232 serial endpoint.

    If ``device_path`` is omitted, an interactive port-selection menu is
    shown.  The opened serial object is returned on success.  ``None`` is
    returned if opening fails or the user presses Ctrl+C, allowing ``main.py``
    to return to its connection-type menu.
    """
    # Retained for compatibility with existing callers. Connections now make
    # one attempt and return control to main.py instead of sleeping/retrying.
    del retry_delay

    try:
        selected_device_path = (
            select_rs232_device() if device_path is None else device_path
        )

        try:
            return open_rs232_port(
                device_path=selected_device_path,
                baud_rate=baud_rate,
            )
        except Exception as error:
            print(
                "Invalid serial device or port unavailable: "
                f"{selected_device_path}"
            )
            print(f"Reason: {error}")
            print(
                "If this is a permissions error, confirm your user is in "
                "the 'dialout' group (a fresh login is required after "
                "being added)."
            )
            print(
                "RS232 connection failed. Returning to connection type "
                "selection.\n"
            )
            return None
    except KeyboardInterrupt:
        print(
            "\nRS232 connection cancelled. Returning to connection type "
            "selection."
        )
        return None
    except Exception as error:
        print(f"\nRS232 connection setup failed: {error}")
        print("Returning to connection type selection.\n")
        return None


__all__ = [
    "connect_rs232_serial",
    "get_rs232_ports",
    "open_rs232_port",
    "select_rs232_device",
]


