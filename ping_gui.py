#!/usr/bin/env python3
"""Start Linux iputils ping on an SSH server toward UE IPv4 addresses.

Uses the original iperf tool's text parser, SSH authentication and retry flow.
Requires: pip install paramiko
Run: python ping_gui.py
"""

import ipaddress
from decimal import Decimal, InvalidOperation
import queue
import re
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


DEFAULT_SERVER_IP = "172.22.82.61"
DEFAULT_SSH_PORT = 22
DEFAULT_USER = ""
DEFAULT_MAX_PARALLEL = 10
CONNECT_RETRIES = 3
RETRY_DELAY = 2


def ping_command(ip, interval="1", size="56", count="10", timeout="2",
                 deadline="0", ttl="64"):
    """Validate all arguments before forming a remote shell command.

    Count/deadline zero omits that limit; size counts ICMP payload bytes.
    """
    ip = str(ipaddress.IPv4Address(ip))
    values = {}
    for name, raw in (("Interval", interval), ("Reply timeout", timeout)):
        try:
            value = Decimal(str(raw).strip())
        except InvalidOperation:
            raise ValueError(f"{name} must be a positive number of seconds.") from None
        if not value.is_finite() or value <= 0 or value > 86400:
            raise ValueError(f"{name} must be greater than 0 and at most 86400 seconds.")
        values[name] = format(value.normalize(), "f")
    integers = []
    for name, raw, minimum, maximum in (
            ("Payload bytes", size, 0, 65507),
            ("Count", count, 0, 2147483647),
            ("Deadline", deadline, 0, 2147483647),
            ("TTL", ttl, 1, 255)):
        text = str(raw).strip()
        if not text.isascii() or not text.isdigit() or not minimum <= int(text) <= maximum:
            raise ValueError(f"{name} must be an integer from {minimum} to {maximum}.")
        integers.append(int(text))
    size, count, deadline, ttl = integers
    command = (f"ping -4 -n -i {values['Interval']} -s {size} "
               f"-W {values['Reply timeout']} -t {ttl}")
    if count:
        command += f" -c {count}"
    if deadline:
        command += f" -w {deadline}"
    return f"{command} {ip}"

IPV4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def extract_ips(text):
    """Extract unique IPv4 addresses in input order, skipping special addresses.

As in the screenshots, this scans the whole text rather than a specific column.
"""
    seen = set()
    result = []
    for match in IPV4_RE.finditer(text):
        ip = match.group(1)
        if ip in seen:
            continue
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if (addr.is_loopback or addr.is_unspecified or addr.is_multicast
                or addr.is_link_local
                or addr == ipaddress.IPv4Address("255.255.255.255")):
            continue
        seen.add(ip)
        result.append(ip)
    return result


class PingGui(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("UE Ping Traffic Tool")
        self.geometry("980x680")
        self.minsize(820, 560)
        self.log_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.workers = []
        self.ssh_clients = []
        self._build_ui()
        self.after(100, self._poll_log)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        pad = {"padx": 5, "pady": 3}
        top = ttk.Frame(self)
        top.pack(fill=tk.X, **pad)
        ttk.Label(top, text="UE list .txt file:").pack(side=tk.LEFT)
        self.file_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.file_var).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        ttk.Button(top, text="Browse...", command=self._browse).pack(side=tk.LEFT)
        ttk.Button(top, text="Load IPs", command=self._load_ips).pack(
            side=tk.LEFT, padx=5)

        params = ttk.LabelFrame(self, text="Parameters")
        params.pack(fill=tk.X, **pad)
        self.interval_var = tk.StringVar(value="1")
        self.size_var = tk.StringVar(value="56")
        self.count_var = tk.StringVar(value="10")
        self.timeout_var = tk.StringVar(value="2")
        self.deadline_var = tk.StringVar(value="0")
        self.ttl_var = tk.StringVar(value="64")
        for column, (label, variable) in enumerate([
                ("Interval (s):", self.interval_var),
                ("Payload bytes:", self.size_var),
                ("Count (0=unlimited):", self.count_var),
                ("Reply timeout (s):", self.timeout_var),
                ("Deadline (s, 0=none):", self.deadline_var),
                ("TTL:", self.ttl_var)]):
            row, col = divmod(column, 3)
            ttk.Label(params, text=label).grid(
                row=row, column=col * 2, sticky=tk.W, **pad)
            ttk.Entry(params, textvariable=variable, width=8).grid(
                row=row, column=col * 2 + 1, **pad)
        self.parallel_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(params, text="Run commands in parallel",
                        variable=self.parallel_var).grid(
                            row=2, column=0, columnspan=2, sticky=tk.W, **pad)
        ttk.Label(params, text="Max parallel SSH sessions:").grid(
            row=2, column=2, sticky=tk.W, **pad)
        self.maxpar_var = tk.StringVar(value=str(DEFAULT_MAX_PARALLEL))
        ttk.Spinbox(params, from_=1, to=200, width=5,
                    textvariable=self.maxpar_var).grid(row=2, column=3, **pad)
        ttk.Label(params, text="Linux iputils ping; count and deadline 0 runs until Stop. "
                  "Targets beyond the parallel limit wait.", wraplength=900).grid(
                      row=3, column=0, columnspan=6, sticky=tk.W, **pad)

        server = ttk.LabelFrame(self, text="Remote ping server (SSH)")
        server.pack(fill=tk.X, **pad)
        self.server_var = tk.StringVar(value=DEFAULT_SERVER_IP)
        self.ssh_port_var = tk.StringVar(value=str(DEFAULT_SSH_PORT))
        self.user_var = tk.StringVar(value=DEFAULT_USER)
        self.pass_var = tk.StringVar()
        for column, (label, variable, width) in enumerate([
                ("Server IP:", self.server_var, 18),
                ("SSH port:", self.ssh_port_var, 6),
                ("Username:", self.user_var, 14),
                ("Password:", self.pass_var, 18)]):
            ttk.Label(server, text=label).grid(
                row=0, column=column * 2, sticky=tk.W, **pad)
            entry = ttk.Entry(server, textvariable=variable, width=width)
            if variable is self.pass_var:
                entry.configure(show="*")
            entry.grid(row=0, column=column * 2 + 1, **pad)

        middle = ttk.Frame(self)
        middle.pack(fill=tk.BOTH, expand=True, **pad)
        left = ttk.LabelFrame(middle, text="Extracted UE IPs (select targets)")
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))
        self.ip_list = tk.Listbox(left, selectmode=tk.EXTENDED,
                                  exportselection=False)
        self.ip_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=3, pady=3)
        sb = ttk.Scrollbar(left, command=self.ip_list.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.ip_list.config(yscrollcommand=sb.set)

        right = ttk.LabelFrame(middle, text="Commands to execute")
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.cmd_text = tk.Text(right, height=8, wrap=tk.NONE, state=tk.DISABLED)
        self.cmd_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=3, pady=3)
        csb = ttk.Scrollbar(right, command=self.cmd_text.yview)
        csb.pack(side=tk.RIGHT, fill=tk.Y)
        self.cmd_text.config(yscrollcommand=csb.set)
        ttk.Button(right, text="Refresh preview", command=self._refresh_preview).pack(
            side=tk.BOTTOM, pady=2)

        actions = ttk.Frame(self)
        actions.pack(fill=tk.X, **pad)
        self.start_btn = ttk.Button(actions, text="Start ping", command=self._start)
        self.start_btn.pack(side=tk.LEFT, padx=5)
        self.stop_btn = ttk.Button(actions, text="Stop", command=self._stop,
                                   state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=5)
        logf = ttk.LabelFrame(self, text="Output")
        logf.pack(fill=tk.BOTH, expand=True, **pad)
        self.log_text = tk.Text(logf, height=10, wrap=tk.NONE, state=tk.DISABLED)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=3, pady=3)
        lsb = ttk.Scrollbar(logf, command=self.log_text.yview)
        lsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.config(yscrollcommand=lsb.set)

    def _log(self, msg):
        self.log_queue.put(msg)

    def _poll_log(self):
        try:
            while True:
                line = self.log_queue.get_nowait()
                if line is None:
                    self.stop_btn.config(state=tk.DISABLED)
                    self.start_btn.config(state=tk.NORMAL)
                    continue
                self.log_text.config(state=tk.NORMAL)
                self.log_text.insert(tk.END, line + "\n")
                self.log_text.see(tk.END)
                self.log_text.config(state=tk.DISABLED)
        except queue.Empty:
            pass
        self.after(100, self._poll_log)

    def _browse(self):
        path = filedialog.askopenfilename(
            title="Select UE list file",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            self.file_var.set(path)
            self._load_ips()

    def _load_ips(self):
        path = self.file_var.get().strip()
        if not path:
            messagebox.showwarning("UE Ping", "Please select a .txt file first.")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            messagebox.showerror("UE Ping", "Cannot read file:\n%s" % exc)
            return
        ips = extract_ips(text)
        self.ip_list.delete(0, tk.END)
        for ip in ips:
            self.ip_list.insert(tk.END, ip)
        if ips:
            self.ip_list.selection_set(0, tk.END)
            self._log("Loaded %d IP(s) from %s" % (len(ips), path))
            self._refresh_preview(ips)
        else:
            self._log("No IPv4 addresses found in %s" % path)
            messagebox.showwarning("UE Ping", "No IPv4 addresses found in the file.")

    def _selected_ips(self):
        return [self.ip_list.get(i) for i in self.ip_list.curselection()]

    def _build_command(self, ip):
        return ping_command(ip, self.interval_var.get(), self.size_var.get(),
                            self.count_var.get(), self.timeout_var.get(),
                            self.deadline_var.get(), self.ttl_var.get())

    def _refresh_preview(self, ips=None):
        ips = ips if ips is not None else self._selected_ips()
        try:
            preview = "\n".join(self._build_command(ip) for ip in ips)
        except ValueError as exc:
            preview = "Invalid ping options: %s" % exc
        self.cmd_text.config(state=tk.NORMAL)
        self.cmd_text.delete("1.0", tk.END)
        self.cmd_text.insert(tk.END, preview)
        self.cmd_text.config(state=tk.DISABLED)

    def _validate(self, ips):
        if not ips:
            messagebox.showwarning("UE Ping", "No IPs selected. Load a file and select targets.")
            return False
        try:
            for ip in ips:
                self._build_command(ip)
        except ValueError as exc:
            messagebox.showerror("UE Ping", str(exc))
            return False
        if not self.server_var.get().strip():
            messagebox.showerror("UE Ping", "Ping server IP is required.")
            return False
        try:
            port = int(self.ssh_port_var.get().strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("UE Ping", "SSH port must be 1-65535.")
            return False
        if not self.user_var.get().strip():
            messagebox.showerror("UE Ping", "Username is required.")
            return False
        if (not self.maxpar_var.get().strip().isdigit()
                or int(self.maxpar_var.get().strip()) < 1):
            messagebox.showerror("UE Ping", "Max parallel SSH sessions must be >= 1.")
            return False
        return True

    def _start(self):
        ips = self._selected_ips()
        if not self._validate(ips):
            return
        self._refresh_preview(ips)
        self.stop_event.clear()
        self.start_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        server = self.server_var.get().strip()
        port = int(self.ssh_port_var.get().strip())
        user = self.user_var.get().strip()
        password = self.pass_var.get()
        commands = [self._build_command(ip) for ip in ips]
        parallel = self.parallel_var.get()
        maxpar = int(self.maxpar_var.get().strip())
        thread = threading.Thread(target=self._run_all, daemon=True, args=(
            server, port, user, password, commands, parallel, maxpar))
        thread.start()
        self.workers.append(thread)

    def _stop(self):
        self.stop_event.set()
        self._log(">>> Stop requested, terminating sessions...")
        for client in list(self.ssh_clients):
            try:
                client.close()
            except Exception:
                pass
        self.ssh_clients.clear()

    def _make_client(self, server, port, user, password):
        import paramiko

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(server, port=port, username=user, password=password,
                       look_for_keys=False, allow_agent=False, timeout=15)
        self.ssh_clients.append(client)
        return client

    def _run_all(self, server, port, user, password, commands, parallel, maxpar):
        try:
            if parallel:
                sem = threading.BoundedSemaphore(maxpar)
                threads = []
                for idx, cmd in enumerate(commands, 1):
                    t = threading.Thread(target=self._run_one, daemon=True,
                                         args=(server, port, user, password, cmd, idx, sem))
                    t.start()
                    threads.append(t)
                self._log("Launched %d command(s), max %d concurrent SSH sessions" % (
                    len(commands), maxpar))
                for t in threads:
                    t.join()
            else:
                for idx, cmd in enumerate(commands, 1):
                    if self.stop_event.is_set():
                        break
                    self._run_one(server, port, user, password, cmd, idx)
        finally:
            for client in list(self.ssh_clients):
                try:
                    client.close()
                except Exception:
                    pass
            self.ssh_clients.clear()
            self._log("=== All done ===")
            self.log_queue.put(None)

    def _run_one(self, server, port, user, password, cmd, idx, sem=None):
        client = None
        try:
            if sem is not None:
                sem.acquire()
            if self.stop_event.is_set():
                return
            self._log("[%d] Connecting to %s:%d ..." % (idx, server, port))
            # Retry: sshd (MaxStartups) may refuse connections when many
            # sessions start at once; retry so every command gets started.
            for attempt in range(1, CONNECT_RETRIES + 1):
                if self.stop_event.is_set():
                    return
                try:
                    client = self._make_client(server, port, user, password)
                    break
                except Exception as exc:
                    if attempt < CONNECT_RETRIES and not self.stop_event.is_set():
                        self._log("[%d] connect attempt %d failed (%s); retrying in %ds..." % (
                            idx, attempt, exc, RETRY_DELAY))
                        time.sleep(RETRY_DELAY)
                    else:
                        self._log("[%d] ERROR: connection failed after %d attempts: %s" % (
                            idx, CONNECT_RETRIES, exc))
                        return
            if self.stop_event.is_set():
                return
            self._log("[%d] Running: %s" % (idx, cmd))
            stdin, stdout, stderr = client.exec_command(cmd, get_pty=True)
            stdin.close()
            for line in iter(stdout.readline, ""):
                if self.stop_event.is_set():
                    break
                self._log("[%d] %s" % (idx, line.rstrip()))
            rc = stdout.channel.recv_exit_status()
            self._log("[%d] finished, exit code=%d" % (idx, rc))
        except Exception as exc:
            if not self.stop_event.is_set():
                self._log("[%d] ERROR: %s" % (idx, exc))
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
                try:
                    self.ssh_clients.remove(client)
                except ValueError:
                    pass
            if sem is not None:
                sem.release()

    def _on_close(self):
        self.stop_event.set()
        for client in list(self.ssh_clients):
            try:
                client.close()
            except Exception:
                pass
        self.destroy()


if __name__ == "__main__":
    app = PingGui()
    app.mainloop()

