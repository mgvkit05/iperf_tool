# iperf_tool

Tkinter GUI for launching remote iperf downlink sessions over SSH.

## Run ping directly on the Linux server

Copy `ping_ues.sh` and the UE text file to your Linux server. No Python or SSH
library is needed; the script uses Bash 4+, awk, and Linux iputils ping.

```bash
# Inspect targets without sending traffic:
bash ping_ues.sh ues.text --dry-run

# Ping all parsed UE IPs concurrently, 100 probes each:
bash ping_ues.sh ues.text -i 1 -s 56 -c 100 -W 2

# Continuous ping until Ctrl+C:
bash ping_ues.sh ues.text -i 1 -s 1400 -c 0

# Ping for 60 seconds, pause 30 seconds, repeat until Ctrl+C:
bash ping_ues.sh ues.text --on 60 --pause 30 --cycles 0

# Run that schedule for 5 cycles, then exit:
bash ping_ues.sh ues.text --on 60 --pause 30 --cycles 5
```

The file extension can be `.txt`, `.text`, or any plain-text extension. Like
the GUI, all columns are scanned; duplicate and special addresses are skipped.
Use `-w` for an overall deadline in seconds, `-t` for TTL, and `-o` to name a
new log directory. Each IP has its own output log. The terminal shows launched
processes and exit results; read a log with `tail -f DIRECTORY/IP.log`.
All selected targets start concurrently. Ctrl+C terminates the script's ping
jobs. Nonzero ping exits are reported and make the script exit nonzero.
`--on` sets the per-UE ping deadline and removes the default 10-probe limit.
It cannot be combined with a positive `-c`. All pings finish before the pause
starts; there is no pause after the last finite cycle. Repeated runs store
separate logs in `cycle-1`, `cycle-2`, etc. Errors are logged and subsequent
cycles continue. `--cycles` defaults to 1; use 0 explicitly to repeat forever.

Run `bash test_ping_ues.sh` for offline parser/argument checks and a regression
test verifying 50 ping jobs start before any finish. It uses a mock ping and
sends no network traffic.

## Ping traffic tool

Run `python ping_gui.py` (requires `pip install paramiko`). Load the same UE
text file, select targets, enter the same SSH credentials, and click Start ping.
The remote server must provide Linux iputils `ping`; commands run on that server
toward each selected UE. The input parser, password authentication, connection
timeout, retries, and one-SSH-connection-per-target flow match the iperf tool.

Controls include interval in seconds, ICMP payload bytes (excluding IP/ICMP
headers), count, reply timeout in seconds, deadline in seconds, and TTL.
Count defaults to 10. Set count to 0 for no count limit, and deadline to 0 for no
deadline. With both set to 0, sessions run until Stop. Parallel-session limits
apply for the full command duration: additional UEs wait for a free slot.
Stop closes active SSH sessions, using the same PTY approach as the iperf tool.
Short intervals may require additional permissions on the server.

The GUI provides command preview and numbered live output. Validate ping
settings before launching; arbitrary shell arguments are not accepted.
Run offline checks with `python -m unittest test_ping_gui -v`.
The earlier iperf EXE does not include this new ping GUI.

## Windows executable

Download [iperf_gui.exe](releases/iperf_gui.exe?raw=true) and double-click it.
Python and Paramiko are bundled; no Python installation is required.
The remote server still needs `./iperf_vue` and the UE receivers must be ready.

This is an unsigned Windows x64 build. The build and Python syntax checks passed,
but startup validation on the build computer was blocked by Windows Application
Control loading the bcrypt dependency. The EXE displayed a startup error there.
Validate startup on your intended computer before distributing or running traffic.
No live SSH or traffic test was performed.

## Build from source

Use Python 3.11 (64-bit) on Windows to create `.build-venv`, then run
`build_exe.ps1`. It installs the pinned dependencies from
`requirements-build.txt` and writes `dist/iperf_gui.exe` using PyInstaller.
