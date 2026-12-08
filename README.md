# Jetson Orin control of the Trimble S9 HP

What this folder is: the Python program that controls the Trimble S9 HP total station from the
Jetson Orin Nano on the Yahboom ROSMASTER A1. It talks to the S9 over Bluetooth (or RS232) using
the same packets as the Windows and Linux S9 programs.

It is a copy of `Linux-Serial-Control-of-Trimble-Total-Station-S9HP`. The only difference: the
Jetson has Python 3.10, which cannot read an f-string that reuses the same quote inside `{...}`
(that needs Python 3.12). 8 print lines were changed from `{status["targetID"]}` to
`{status['targetID']}`. Nothing else changed.

| File | Lines changed |
|---|---|
| `turnTotalStation.py` | 46-48 |
| `setSearchWindow.py` | 62-65 |
| `setTargetMultiTrackSearchLock.py` | 30 |

## Files

| File | What it does |
|---|---|
| `main.py` | Menu (state machine): connect, init, then 100-400, 900, 999, 1000 |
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

## Run

```
cd ~/Jetson-Orin-Control-of-Trimble-S9HP
python3 main.py
```
Choose 1 (Bluetooth), pick 38051362 from the paired list, then the channel it finds.
