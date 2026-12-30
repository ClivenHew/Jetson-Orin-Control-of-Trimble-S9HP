# Jetson Orin control of the Trimble S9 HP

What this folder is: the Python program that controls the Trimble S9 HP total station from the
Jetson Orin Nano on the Yahboom ROSMASTER A1. It talks to the S9 over Bluetooth (or RS232) using
the same packets as the Windows and Linux S9 programs.

There are two ways to run it. Only one can use the S9 at a time:

- **From the web dashboard**: `dashboardMain.py` starts with the Jetson and waits. When someone presses
  Connect on the S9 page, it connects to the S9 by its Bluetooth address and logs in. Nobody has to
  choose a device or channel.
- **By hand**: `main.py` shows the menu in a terminal.

It started as a copy of `Linux-Serial-Control-of-Trimble-Total-Station-S9HP`. First difference: the
Jetson has Python 3.10, which cannot read an f-string that reuses the same quote inside `{...}`
(that needs Python 3.12). 8 print lines were changed from `{status["targetID"]}` to
`{status['targetID']}`.

| File | Lines changed |
|---|---|
| `turnTotalStation.py` | 46-48 |
| `setSearchWindow.py` | 62-65 |
| `setTargetMultiTrackSearchLock.py` | 30 |

Second difference (2026-12-30), for the dashboard: `BluetoothInit.py` and `backgroundStream.py` also
note which login step worked and when data last arrived; `setTargetMultiTrackSearchLock.py` accepts the
prism ID from the dashboard; `main.py` creates its log folder if it is missing.
The packets sent to the S9 are the same.

## Files

| File | What it does |
|---|---|
| `main.py` | Menu (state machine): connect, init, then 100-400, 900, 999, 1000 |
| `dashboardMain.py` | The same commands and menu numbers for the web dashboard, connecting when the dashboard says so |
| `s9Settings.py` | The S9's Bluetooth address, network port, and retry times. Change them here |
| `autoConnect.py` | Opens the Bluetooth link without asking, using `bluetoothConnect.py` |
| `webLink.py` | Listens for the dashboard on this Jetson's Tailscale address, port 9100 |
| `dashboardStatus.py` | Builds the status the web page shows |
| `dashboardResection.py` | Reads `S9 HP Measurements.txt` and runs the resection (400) for the web page |
| `saveMeasurement.py` | Adds each dashboard measurement to `S9 HP Measurements.txt` |
| `rollingLog.py` | Keeps the all-day log small: 5 files of about 20 MB (`DashboardLog_...txt`) |
| `autostart/` | Starts `dashboardMain.py` when the Jetson switches on (see its README) |
| `bluetoothConnect.py` | Picks the paired S9, finds its serial channel, opens `/dev/rfcommN` |
| `RS232Connect.py` | Opens a USB-serial port instead of Bluetooth |
| `BluetoothInit.py`, `RS232Init.py` | Handshake, login and start-up commands |
| `backgroundStream.py` | Reads angles, distance and status from the S9 stream in the background |
| `turnTotalStation.py`, `changeFace.py`, `setSearchWindow.py`, ... | One file per command |
| `calculateResection.py` | 3-prism resection (menu 400) |
| `SDK Communication/` | Arduino tools used to sniff the Trimble SDK packets (not needed on the Jetson) |

## Set up on the Jetson (once)

1. Pair the S9 (S9 switched on, close any other Bluetooth connection to it):
   ```
   bluetoothctl
   power on
   agent on
   scan on            # wait for 00:12:F3:48:26:B0 (shows as 38051362)
   scan off
   pair 00:12:F3:48:26:B0
   trust 00:12:F3:48:26:B0
   exit
   ```
   If the S9 does not appear, `hcitool scan` lists only classic Bluetooth devices.
2. Let the program start the Bluetooth serial link without a password:
   ```
   echo "jetson ALL=(root) NOPASSWD: /usr/bin/rfcomm" | sudo tee /etc/sudoers.d/rfcomm
   sudo chmod 440 /etc/sudoers.d/rfcomm
   ```
3. Let your user open serial ports, then reboot:
   ```
   sudo usermod -aG dialout jetson
   sudo reboot
   ```
4. Get the code and pyserial:
   ```
   cd ~
   git clone https://github.com/ClivenHew/Jetson-Orin-Control-of-Trimble-S9HP.git
   pip3 install pyserial
   ```

## Run for the dashboard

Install the service once with the steps in `autostart/README.md`. After that the
dashboard's S9 page decides:

- **Connect**: connects and logs in, and keeps trying until it works or you press **Cancel**.
- If the link drops while connected, it connects again by itself.
- **Disconnect**: logs out, releases Bluetooth and stays disconnected, so another controller can use the S9.
- After a Jetson restart the S9 stays disconnected until someone presses Connect.

**Get measurements (190)** on the page adds a row to
`~/Desktop/Trimble Serial Communication/Measurements/S9 HP Measurements.txt`, in the same format as the
Windows program. As there, a row is saved only when the S9 sends a distance that differs from the previous
one, so an old distance is never saved by mistake. `main.py` (the menu) does not save.

## Run by hand

```
sudo systemctl stop s9-dashboard      # only if the service is installed
cd ~/Jetson-Orin-Control-of-Trimble-S9HP
python3 main.py
```
Choose 1 (Bluetooth), pick 38051362 from the paired list, then the channel it finds.
