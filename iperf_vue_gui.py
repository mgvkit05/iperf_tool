#!/usr/bin/env python3
"""Tkinter tool for starting remote iperf2 downlink commands for UE addresses.

Reconstructed from supplied screenshots. Cropped text and UI layout have been
completed. DEFAULT_MAX_PARALLEL, CONNECT_RETRIES and RETRY_DELAY were not visible;
their values below are reconstruction assumptions. This preserves the original
connection-per-command design, including its known SSH connection burst issue.

Requires: pip install paramiko
Run: py -3.12 iperf_vue_gui.py
"""

import ipaddress
import queue
import re
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import paramiko


DEFAULT_SERVER_IP = "172.22.82.61"
DEFAULT_SSH_PORT = 22
DEFAULT_USER = ""
DEFAULT_T = "3000"
DEFAULT_LEN = "1380"
DEFAULT_PORT = "8573"
DEFAULT_BW = "3000M"
# Assumed values: these three constants were outside the supplied screenshots.
DEFAULT_MAX_PARALLEL = 10
CONNECT_RETRIES = 3
RETRY_DELAY = 2
IPERF_BIN = "./iperf_vue"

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


class IperfGui(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("iperf-vue - VUE Traffic Tool")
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
        self.t_var = tk.StringVar(value=DEFAULT_T)
        self.l_var = tk.StringVar(value=DEFAULT_LEN)
        self.p_var = tk.StringVar(value=DEFAULT_PORT)
        self.b_var = tk.StringVar(value=DEFAULT_BW)
        for column, (label, variable) in enumerate([
                ("-t (duration):", self.t_var), ("-l (len):", self.l_var),
                ("-p (port):", self.p_var), ("-b (bandwidth):", self.b_var)]):
            ttk.Label(params, text=label).grid(
                row=0, column=column * 2, sticky=tk.W, **pad)
            ttk.Entry(params, textvariable=variable, width=8).grid(
                row=0, column=column * 2 + 1, **pad)
        self.parallel_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(params, text="Run commands in parallel",
                        variable=self.parallel_var).grid(
                            row=0, column=8, sticky=tk.W, padx=20)
        ttk.Label(params, text="Max parallel SSH sessions:").grid(
            row=0, column=9, sticky=tk.W, **pad)
        self.maxpar_var = tk.StringVar(value=str(DEFAULT_MAX_PARALLEL))
        ttk.Spinbox(params, from_=1, to=200, width=5,
                    textvariable=self.maxpar_var).grid(row=0, column=10, **pad)

        server = ttk.LabelFrame(self, text="Remote iperf server (SSH)")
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
        self.start_btn = ttk.Button(actions, text="Start iperf", command=self._start)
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
            messagebox.showwarning("iperf-vue", "Please select a .txt file first.")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            messagebox.showerror("iperf-vue", "Cannot read file:\n%s" % exc)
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
            messagebox.showwarning("iperf-vue", "No IPv4 addresses found in the file.")

    def _selected_ips(self):
        return [self.ip_list.get(i) for i in self.ip_list.curselection()]

    def _build_command(self, ip):
        return "%s -u -i1 -l%s -p%s -t%s -b%s -c%s" % (
            IPERF_BIN, self.l_var.get().strip(), self.p_var.get().strip(),
            self.t_var.get().strip(), self.b_var.get().strip(), ip)

    def _refresh_preview(self, ips=None):
        ips = ips if ips is not None else self._selected_ips()
        self.cmd_text.config(state=tk.NORMAL)
        self.cmd_text.delete("1.0", tk.END)
        self.cmd_text.insert(tk.END, "\n".join(self._build_command(ip) for ip in ips))
        self.cmd_text.config(state=tk.DISABLED)

    def _validate(self, ips):
        if not ips:
            messagebox.showwarning("iperf-vue", "No IPs selected. Load a file and select targets.")
            return False
        if not self.t_var.get().strip().isdigit():
            messagebox.showerror("iperf-vue", "-t must be a positive integer.")
            return False
        if not self.server_var.get().strip():
            messagebox.showerror("iperf-vue", "iperf server IP is required.")
            return False
        try:
            port = int(self.ssh_port_var.get().strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("iperf-vue", "SSH port must be 1-65535.")
            return False
        if not self.user_var.get().strip():
            messagebox.showerror("iperf-vue", "Username is required.")
            return False
        if (not self.maxpar_var.get().strip().isdigit()
                or int(self.maxpar_var.get().strip()) < 1):
            messagebox.showerror("iperf-vue", "Max parallel SSH sessions must be >= 1.")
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
            self.stop_btn.config(state=tk.DISABLED)
            self.start_btn.config(state=tk.NORMAL)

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
    app = IperfGui()
    app.mainloop()
