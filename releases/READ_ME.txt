IPerf GUI for Windows (64-bit)

Double-click iperf_gui.exe. Python does not need to be installed.
Choose your UE list text file, enter the SSH server credentials, and start.

The remote server must already have ./iperf_vue available in the SSH login
working directory. UE receivers and network connectivity must be configured.
The remote iperf binary is not included in this Windows executable.

Built from the current local iperf_gui.py, using Python 3.11.9 and PyInstaller.
SSH behavior is unchanged by packaging. No live SSH/traffic test was performed.
The executable is not digitally signed.

Validation: Python syntax compilation passed and the EXE build completed.
Startup could not be validated on the build PC: Windows Application Control
blocked loading the bcrypt dependency, and the EXE showed a startup error.
This package needs a startup check on the intended Windows computer before use.
