#The S9 sends data all day, so one endless log file would fill the Jetson's storage.
#This behaves like an open file for log_data(), starts a new file when the current one
#is full, and keeps only the newest few.
from datetime import datetime


class RollingLog:
    def __init__(self, folder, sizeLimit, filesKept):
        self.folder = folder
        self.sizeLimit = sizeLimit
        self.filesKept = filesKept
        self.file = None
        self._open()

    def _open(self):
        if self.file is not None:
            self.file.close()

        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"DashboardLog_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.txt"
        self.file = open(self.folder / name, "a", encoding="utf-8")

        #Only this program's own logs are deleted, never TrimbleLog_ files from main.py
        for old in sorted(self.folder.glob("DashboardLog_*.txt"))[:-self.filesKept]:
            old.unlink(missing_ok=True)

    def write(self, text):
        if self.file.tell() > self.sizeLimit:
            self._open()
        self.file.write(text)

    def flush(self):
        self.file.flush()

    def close(self):
        self.file.close()
