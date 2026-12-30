#Settings for the automatic connection (dashboardMain.py). Change them here only.
from pathlib import Path

#The total station. The address never changes; the number in the menu list does.
s9Address = "00:12:F3:48:26:B0"
s9Name = "38051362"
s9Channel = 1
s9BaudRate = 115200

#Where the dashboard reaches this program. None = this Jetson's own Tailscale address.
listenAddress = None
listenPort = 9100

#Retrying
loginAttempts = 3            #logins to try on one Bluetooth link before making a new link
shortestRetryDelay = 5       #seconds to wait after the first failed Bluetooth attempt
longestRetryDelay = 30       #the wait doubles after each failure, up to this
silenceLimit = 15            #seconds without any data from the S9 before the link counts as lost

#Files
dataFolder = Path.home() / "Desktop" / "Trimble Serial Communication"
measurementFolder = dataFolder / "Measurements"
logSizeLimit = 20_000_000    #bytes in one log file
logFilesKept = 5             #older log files from this program are deleted
