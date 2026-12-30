# autostart: start the dashboard link when the Jetson switches on

What this folder is: `s9-dashboard.service`, a systemd service file. systemd is the part of
Ubuntu that starts programs at boot and starts them again if they stop. This file tells it to
run `../dashboardMain.py` as the user `jetson`. The program then only waits for the dashboard. It does
not connect to the S9 until someone presses **Connect** on the S9 page.

## Install (once)

```
sudo cp ~/Jetson-Orin-Control-of-Trimble-S9HP/autostart/s9-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now s9-dashboard
```

## Everyday commands

| Command | What it does |
|---|---|
| `systemctl status s9-dashboard` | Is it running? (press q to leave) |
| `journalctl -u s9-dashboard -f` | Watch what it is doing (Ctrl+C to leave) |
| `sudo systemctl restart s9-dashboard` | Start it again, for example after a `git pull` |
| `sudo systemctl stop s9-dashboard` | Stop it, so that you can use `main.py` |
| `sudo systemctl start s9-dashboard` | Start it again afterwards |
| `sudo systemctl disable --now s9-dashboard` | Stop it and do not start it at boot any more |
