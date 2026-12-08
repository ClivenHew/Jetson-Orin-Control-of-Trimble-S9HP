# SDK Communication: packet sniffing tools

What this folder is: the tools used to work out the S9 packet protocol. Two Arduino MKR WiFi 1010
boards relay the traffic between the Trimble SDK and the instrument so a laptop can log it.
They are not used when the Jetson controls the S9.

| Item | What it does |
|---|---|
| `Arduino1_SDKtoArduino2/` | Sketch for the Arduino on the SDK side |
| `Arduino2_Arduino1toLaptop/` | Sketch for the Arduino that passes the traffic to the laptop |
| `SDKMain.py` | Logs the relayed Bluetooth traffic on the laptop |
| `RS232_SDKMain.py` | Same, for an RS232 connection |
