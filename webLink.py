#The door the dashboard knocks on: a small network server on this Jetson.
#One JSON message per line, in both directions.
#  dashboard -> Jetson  {"case": "310", "id": 7}            {"case": "hb"} every 2 s
#  Jetson -> dashboard  {"type": "status", ...}             5 times a second
#                       {"type": "measurements", ...}       when the measurement file changes
#                       {"type": "result", "id": 7, "ok": true, "message": "...", "data": {...}}
#It listens on the Tailscale address only, so it cannot be reached from the site Wi-Fi or
#from the internet.
import json
import socket
import subprocess
import threading
import time

import s9Settings

statusInterval = 0.2
clientTimeout = 10           #the dashboard sends "hb" every 2 s; drop it after this much silence
longestLine = 4096


class Client:
    def __init__(self, connection):
        self.connection = connection
        self.lock = threading.Lock()
        self.open = True

    def send(self, message):
        data = (json.dumps(message, allow_nan=False) + "\n").encode()
        try:
            with self.lock:
                self.connection.sendall(data)
        except OSError:
            self.close()

    def close(self):
        self.open = False
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def tailscale_address():
    if s9Settings.listenAddress:
        return s9Settings.listenAddress
    try:
        result = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5)
        return result.stdout.split()[0] if result.returncode == 0 and result.stdout.split() else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _send_status(client, getStatus, getMeasurements):
    sentVersion = None
    while client.open:
        try:
            client.send({"type": "status", **getStatus()})
            version, rows = getMeasurements()
            if version != sentVersion:
                client.send({"type": "measurements", "rows": rows})
                sentVersion = version
        except Exception as error:
            print(f"[Dashboard] Could not send status: {error}")
        time.sleep(statusInterval)


def _serve_client(client, address, onCommand, getStatus, getMeasurements):
    print(f"[Dashboard] Connected from {address[0]}")
    client.connection.settimeout(clientTimeout)
    threading.Thread(target=_send_status, args=(client, getStatus, getMeasurements), daemon=True).start()
    buffer = bytearray()

    try:
        while client.open:
            received = client.connection.recv(4096)
            if not received:
                break
            buffer.extend(received)

            while b"\n" in buffer:
                line, _, rest = bytes(buffer).partition(b"\n")
                buffer = bytearray(rest)
                try:
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise ValueError
                except ValueError:
                    print("[Dashboard] Ignored a message that is not valid.")
                    continue
                if message.get("case") != "hb":
                    onCommand(message, client.send)

            if len(buffer) > longestLine:
                print("[Dashboard] Message too long, closing the connection.")
                break
    except OSError:
        pass
    finally:
        client.close()
        client.connection.close()
        print(f"[Dashboard] Disconnected: {address[0]}")


def _run(onCommand, getStatus, getMeasurements):
    #Tailscale can start later than this program after a reboot, so keep trying.
    complained = False
    while True:
        address = tailscale_address()
        try:
            if address is None:
                raise OSError("this Jetson has no Tailscale address yet")
            server = socket.create_server((address, s9Settings.listenPort))
        except OSError as error:
            if not complained:
                print(f"[Dashboard] Cannot listen yet ({error}). Trying every 5 seconds.")
                complained = True
            time.sleep(5)
            continue

        complained = False
        print(f"[Dashboard] Waiting for the dashboard on {address}:{s9Settings.listenPort}")
        with server:
            while True:
                try:
                    connection, peer = server.accept()
                except OSError as error:
                    print(f"[Dashboard] Listening stopped: {error}")
                    break
                threading.Thread(
                    target=_serve_client,
                    args=(Client(connection), peer, onCommand, getStatus, getMeasurements),
                    daemon=True,
                ).start()


def start_web_link(onCommand, getStatus, getMeasurements):
    threading.Thread(target=_run, args=(onCommand, getStatus, getMeasurements), daemon=True).start()
