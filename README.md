# iperf_tool

Tkinter GUI for launching remote iperf downlink sessions over SSH.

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
