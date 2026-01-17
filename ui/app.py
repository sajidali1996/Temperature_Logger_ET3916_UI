from __future__ import annotations

import csv
import os
import queue
import threading
from datetime import datetime

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from serial.tools import list_ports

from temperature_logger.config import AppSettings, SettingsStore
from temperature_logger.logging.excel_writer import ensure_workbook, make_excel_filename
from temperature_logger.ui.plot_controller import PlotController
from temperature_logger.ui.widgets import ScrollableFrame
from temperature_logger.workers.reader_worker import reader_worker


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ET3916 Temperature Logger")
        self.geometry("1200x760")

        self.stop_evt = threading.Event()
        self.out_q: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None

        # settings
        self.store = SettingsStore()
        self.settings: AppSettings = self.store.load()

        # internal state
        self.excel_path: str = ""
        self.channel_names = list(self.settings.channel_names)  # always length 64

        # plot controller
        self.plot = PlotController(max_points=self.settings.max_points)

        # build UI
        self._build_ui()
        self._refresh_com_ports()

        # initial fill from settings
        if self.settings.output_dir:
            self.dir_var.set(self.settings.output_dir)
        self.ch_var.set(str(self.settings.channel_count))
        self.int_var.set(str(self.settings.interval_s))
        self.max_points_var.set(str(self.settings.max_points))

        self._rebuild_channel_name_editor()
        self._rebuild_plot_checklist()

        # traces
        self.ch_var.trace_add("write", lambda *_: self._on_channels_changed())
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._on_tab_changed())

        # loops
        self._poll_queue()
        self._plot_tick()

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- UI ----------
    def _build_ui(self) -> None:
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=8)

        self.tab_logger = ttk.Frame(self.nb)
        self.tab_plot = ttk.Frame(self.nb)
        self.tab_names = ttk.Frame(self.nb)

        self.nb.add(self.tab_logger, text="Logger")
        self.nb.add(self.tab_plot, text="Live Plot")
        self.nb.add(self.tab_names, text="Channel Names")

        self._build_logger_tab()
        self._build_plot_tab()
        self._build_names_tab()

    def _build_logger_tab(self) -> None:
        top = ttk.Frame(self.tab_logger)
        top.pack(fill="x", padx=8, pady=8)

        ttk.Label(top, text="COM Port:").grid(row=0, column=0, sticky="w")
        self.com_var = tk.StringVar(value="")
        self.com_combo = ttk.Combobox(top, textvariable=self.com_var, width=12, state="readonly")
        self.com_combo.grid(row=0, column=1, sticky="w")

        ttk.Button(top, text="Refresh", command=self._refresh_com_ports).grid(row=0, column=2, sticky="w", padx=6)

        ttk.Label(top, text="Channels:").grid(row=0, column=3, sticky="w", padx=(20, 0))
        self.ch_var = tk.StringVar(value="8")
        self.ch_combo = ttk.Combobox(
            top, textvariable=self.ch_var, width=8, state="readonly",
            values=[str(i) for i in range(1, 65)]
        )
        self.ch_combo.grid(row=0, column=4, sticky="w")

        ttk.Label(top, text="Read interval (s):").grid(row=0, column=5, sticky="w", padx=(20, 0))
        self.int_var = tk.StringVar(value="2")
        ttk.Entry(top, textvariable=self.int_var, width=10).grid(row=0, column=6, sticky="w")

        mid = ttk.Frame(self.tab_logger)
        mid.pack(fill="x", padx=8, pady=8)

        ttk.Label(mid, text="Output directory:").grid(row=0, column=0, sticky="w")
        self.dir_var = tk.StringVar(value="")
        ttk.Entry(mid, textvariable=self.dir_var, width=90, state="readonly").grid(row=0, column=1, sticky="w")
        ttk.Button(mid, text="Browse...", command=self._browse_dir).grid(row=0, column=2, sticky="w", padx=6)

        controls = ttk.Frame(self.tab_logger)
        controls.pack(fill="x", padx=8, pady=8)

        self.start_btn = ttk.Button(controls, text="Start", command=self.start)
        self.start_btn.grid(row=0, column=0, sticky="w")

        self.stop_btn = ttk.Button(controls, text="Stop", command=self.stop, state="disabled")
        self.stop_btn.grid(row=0, column=1, sticky="w", padx=8)

        self.file_var = tk.StringVar(value="")
        ttk.Label(controls, textvariable=self.file_var).grid(row=0, column=2, sticky="w", padx=10)

        bottom = ttk.Frame(self.tab_logger)
        bottom.pack(fill="both", expand=True, padx=8, pady=8)

        ttk.Label(bottom, text="Current readings / status:").pack(anchor="w")
        self.text = tk.Text(bottom, wrap="none")
        self.text.pack(fill="both", expand=True, pady=6)
        self.text.configure(state="disabled")

    def _build_plot_tab(self) -> None:
        left = ttk.Frame(self.tab_plot)
        left.pack(side="left", fill="y", padx=8, pady=8)

        ttk.Label(left, text="Select channels to plot (no limit):").pack(anchor="w")
        self.plot_list_frame = ScrollableFrame(left, height=360)
        self.plot_list_frame.pack(fill="x", pady=6)

        btn_row = ttk.Frame(left)
        btn_row.pack(fill="x", pady=6)
        ttk.Button(btn_row, text="Clear", command=self._plot_clear_selection).pack(side="left")
        ttk.Button(btn_row, text="Select All", command=self._plot_select_all).pack(side="left", padx=6)
        ttk.Button(btn_row, text="Select First 8", command=self._plot_select_first8).pack(side="left", padx=6)

        mp = ttk.Frame(left)
        mp.pack(fill="x", pady=6)
        ttk.Label(mp, text="Max points:").pack(side="left")
        self.max_points_var = tk.StringVar(value="300")
        ttk.Entry(mp, textvariable=self.max_points_var, width=10).pack(side="left", padx=6)
        ttk.Button(mp, text="Apply", command=self._apply_max_points).pack(side="left")

        ttk.Label(left, text="Min/Max (visible window):").pack(anchor="w", pady=(10, 0))
        self.minmax_box = tk.Text(left, width=42, height=14)
        self.minmax_box.pack(fill="both", expand=False, pady=6)
        self.minmax_box.configure(state="disabled")

        right = ttk.Frame(self.tab_plot)
        right.pack(side="right", fill="both", expand=True, padx=8, pady=8)

        self.fig = Figure(figsize=(8, 4), dpi=100)
        self.ax = self.fig.add_subplot(111)
        self.ax.set_title("Live Temperature")
        self.ax.set_xlabel("Time")
        self.ax.set_ylabel("Temperature (°C)")

        self.canvas = FigureCanvasTkAgg(self.fig, master=right)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        self.plot_vars = [tk.IntVar(value=0) for _ in range(64)]

    def _build_names_tab(self) -> None:
        top = ttk.Frame(self.tab_names)
        top.pack(fill="x", padx=8, pady=8)
        ttk.Label(top, text="Rename channels (used in UI + plot + Excel headers for new files):").pack(anchor="w")

        self.names_container = ttk.Frame(self.tab_names)
        self.names_container.pack(fill="both", expand=True, padx=8, pady=8)

        btns = ttk.Frame(self.tab_names)
        btns.pack(fill="x", padx=8, pady=8)

        ttk.Button(btns, text="Import Names from CSV", command=self._import_names_from_csv).pack(side="left")
        ttk.Button(btns, text="Save Names", command=self._save_channel_names).pack(side="left", padx=8)
        ttk.Button(btns, text="Reset to CH01..", command=self._reset_channel_names).pack(side="left", padx=8)

        self.names_status = tk.StringVar(value="")
        ttk.Label(btns, textvariable=self.names_status).pack(side="left", padx=12)

    # ---------- Settings ----------
    def _save_settings(self) -> None:
        self.settings.output_dir = self.dir_var.get().strip()
        self.settings.channel_count = self._selected_channel_count()
        self.settings.interval_s = self._selected_interval()
        self.settings.max_points = self.plot.max_points
        self.settings.channel_names = list(self.channel_names)
        self.store.save(self.settings)

    # ---------- Helpers ----------
    def _browse_dir(self) -> None:
        path = filedialog.askdirectory(title="Select output directory")
        if path:
            self.dir_var.set(path)
            self._save_settings()

    def _refresh_com_ports(self) -> None:
        ports = [p.device for p in list_ports.comports()]
        self.com_combo["values"] = ports
        if ports and (self.com_var.get() not in ports):
            self.com_var.set(ports[0])
        if not ports:
            self.com_var.set("")

    def _set_running(self, running: bool) -> None:
        self.start_btn.configure(state=("disabled" if running else "normal"))
        self.stop_btn.configure(state=("normal" if running else "disabled"))
        self.ch_combo.configure(state=("disabled" if running else "readonly"))
        self.com_combo.configure(state=("disabled" if running else "readonly"))

    def _append_text(self, s: str, replace: bool = False) -> None:
        self.text.configure(state="normal")
        if replace:
            self.text.delete("1.0", "end")
        self.text.insert("end", s)
        self.text.see("end")
        self.text.configure(state="disabled")

    def _selected_channel_count(self) -> int:
        try:
            ch = int(self.ch_var.get().strip())
            if 1 <= ch <= 64:
                return ch
        except Exception:
            pass
        return 8

    def _selected_interval(self) -> float:
        try:
            v = float(self.int_var.get().strip())
            if v > 0:
                return v
        except Exception:
            pass
        return 2.0

    def _current_channel_labels(self, count: int) -> list[str]:
        labels = []
        for i in range(count):
            name = (self.channel_names[i] or "").strip()
            labels.append(name if name else f"CH{i+1:02d}")
        return labels

    # ---------- Channel Names editor ----------
    def _rebuild_channel_name_editor(self) -> None:
        for w in self.names_container.winfo_children():
            w.destroy()

        count = self._selected_channel_count()
        labels = self._current_channel_labels(count)

        self.name_vars: list[tk.StringVar] = []
        cols = 4
        for i in range(count):
            r = i // cols
            c = (i % cols) * 2
            ttk.Label(self.names_container, text=f"CH{i+1:02d}:").grid(row=r, column=c, sticky="e", padx=4, pady=4)
            v = tk.StringVar(value=labels[i])
            self.name_vars.append(v)
            ttk.Entry(self.names_container, textvariable=v, width=22).grid(row=r, column=c + 1, sticky="w", padx=4, pady=4)

        self.names_status.set("")

    def _save_channel_names(self) -> None:
        count = self._selected_channel_count()
        for i in range(count):
            self.channel_names[i] = self.name_vars[i].get().strip() or f"CH{i+1:02d}"
        self.names_status.set("Saved (and remembered).")
        self._rebuild_plot_checklist()
        self._save_settings()

    def _reset_channel_names(self) -> None:
        count = self._selected_channel_count()
        for i in range(count):
            self.channel_names[i] = f"CH{i+1:02d}"
            self.name_vars[i].set(self.channel_names[i])
        self.names_status.set("Reset.")
        self._rebuild_plot_checklist()
        self._save_settings()

    def _import_names_from_csv(self) -> None:
        path = filedialog.askopenfilename(
            title="Select CSV file",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        if not path:
            return

        try:
            with open(path, "r", newline="", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                first_row = next(reader, None)

            if not first_row:
                raise ValueError("CSV file has no rows.")

            count = self._selected_channel_count()
            # take first row cells, trim, map onto channels
            names = [(c or "").strip() for c in first_row]
            for i in range(count):
                if i < len(names) and names[i]:
                    self.channel_names[i] = names[i]
                else:
                    # keep existing if CSV doesn't provide
                    self.channel_names[i] = (self.channel_names[i] or f"CH{i+1:02d}").strip()

            # refresh UI
            self._rebuild_channel_name_editor()
            self._rebuild_plot_checklist()
            self.names_status.set(f"Imported {min(len(names), count)} names from CSV.")
            self._save_settings()

        except Exception as e:
            messagebox.showerror("CSV Import Error", f"Failed to import names:\n{e}")

    # ---------- Plot checklist ----------
    def _rebuild_plot_checklist(self) -> None:
        for w in self.plot_list_frame.inner.winfo_children():
            w.destroy()

        count = self._selected_channel_count()
        labels = self._current_channel_labels(count)

        for i in range(count):
            txt = f"{i+1:02d} - {labels[i]}"
            ttk.Checkbutton(
                self.plot_list_frame.inner,
                text=txt,
                variable=self.plot_vars[i],
            ).pack(anchor="w", pady=2)

        # unset beyond count
        for i in range(count, 64):
            self.plot_vars[i].set(0)

        # default: if nothing selected, select first
        if count > 0 and self._plot_selected_indices() == []:
            self.plot_vars[0].set(1)

    def _plot_selected_indices(self) -> list[int]:
        count = self._selected_channel_count()
        return [i for i in range(count) if self.plot_vars[i].get() == 1]

    def _plot_clear_selection(self) -> None:
        count = self._selected_channel_count()
        for i in range(count):
            self.plot_vars[i].set(0)

    def _plot_select_all(self) -> None:
        count = self._selected_channel_count()
        for i in range(count):
            self.plot_vars[i].set(1)

    def _plot_select_first8(self) -> None:
        count = self._selected_channel_count()
        for i in range(count):
            self.plot_vars[i].set(1 if i < 8 else 0)

    def _apply_max_points(self) -> None:
        try:
            n = int(self.max_points_var.get())
            if n <= 10:
                raise ValueError
        except Exception:
            messagebox.showerror("Invalid", "Max points must be an integer > 10")
            return
        self.plot.set_history_size(n)
        self._save_settings()

    def _update_minmax_box(self, selected: list[int], labels: list[str]) -> None:
        self.minmax_box.configure(state="normal")
        self.minmax_box.delete("1.0", "end")

        if not selected:
            self.minmax_box.insert("end", "No channels selected.\n")
            self.minmax_box.configure(state="disabled")
            return

        for idx in selected:
            mn, mx = self.plot.minmax(idx)
            name = labels[idx] if idx < len(labels) else f"CH{idx+1:02d}"
            if mn is None:
                self.minmax_box.insert("end", f"{idx+1:02d} - {name}\n  (no data)\n\n")
            else:
                self.minmax_box.insert("end", f"{idx+1:02d} - {name}\n  min: {mn:.3f}  max: {mx:.3f}\n\n")

        self.minmax_box.configure(state="disabled")

    # ---------- Tab sync ----------
    def _on_channels_changed(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        # keep settings updated
        self._save_settings()
        self._rebuild_channel_name_editor()
        self._rebuild_plot_checklist()

    def _on_tab_changed(self) -> None:
        if self.nb.index(self.nb.select()) == 1:
            self._rebuild_plot_checklist()

    # ---------- Plot tick ----------
    def _plot_tick(self) -> None:
        ch_count = self._selected_channel_count()
        labels = self._current_channel_labels(ch_count)
        selected = self._plot_selected_indices()

        xs = list(self.plot.history_x)
        self.ax.clear()
        self.ax.set_title("Live Temperature (multi-channel)")
        self.ax.set_xlabel("Time")
        self.ax.set_ylabel("Temperature (°C)")

        if xs and selected:
            x_idx = list(range(len(xs)))

            # Plot every selected channel (no limit)
            for idx in selected:
                ys = list(self.plot.history_y[idx])
                if len(ys) == len(x_idx) and ys:
                    name = labels[idx] if idx < len(labels) else f"CH{idx+1:02d}"
                    self.ax.plot(x_idx, ys, label=f"{idx+1:02d}-{name}")

            # x ticks
            if len(xs) > 1:
                tick_step = max(1, len(xs) // 8)
                ticks = list(range(0, len(xs), tick_step))
                self.ax.set_xticks(ticks)
                self.ax.set_xticklabels([xs[i] for i in ticks], rotation=30, ha="right")

            # legend: if too many channels it becomes big; still works
            if len(selected) <= 12:
                self.ax.legend(loc="upper right")
            else:
                self.ax.legend(loc="upper right", fontsize="x-small", ncol=2)

            self.ax.relim()
            self.ax.autoscale_view()

        self.canvas.draw()
        self._update_minmax_box(selected, labels)

        self.after(500, self._plot_tick)

    # ---------- Start/Stop ----------
    def start(self) -> None:
        com = self.com_var.get().strip()
        out_dir = self.dir_var.get().strip()

        if not com:
            messagebox.showerror("Missing COM Port", "Please select a COM port.")
            return
        if not out_dir or not os.path.isdir(out_dir):
            messagebox.showerror("Missing Output Directory", "Please choose a valid output directory.")
            return

        try:
            ch = int(self.ch_var.get())
            interval_s = float(self.int_var.get())
            if not (1 <= ch <= 64) or interval_s <= 0:
                raise ValueError
        except Exception:
            messagebox.showerror("Invalid Settings", "Channels must be 1–64 and interval must be > 0.")
            return

        # Save names + settings before logging (headers use these names)
        self._save_channel_names()
        self._save_settings()

        headers = ["Timestamp"] + self._current_channel_labels(ch)

        self.excel_path = os.path.join(out_dir, make_excel_filename(ch))
        try:
            ensure_workbook(self.excel_path, headers)
        except Exception as e:
            messagebox.showerror("Excel error", f"Failed to setup Excel file:\n{e}")
            return

        self.file_var.set(f"Logging to: {self.excel_path}")
        self._append_text(f"Started. COM={com}, Channels={ch}, Interval={interval_s}s\n", replace=True)

        # reset plot history
        self.plot.clear()

        self.stop_evt.clear()
        self.worker = threading.Thread(
            target=reader_worker,
            args=(self.stop_evt, self.out_q, com, ch, interval_s, self.excel_path, 120.0),
            daemon=True,
        )
        self.worker.start()
        self._set_running(True)

    def stop(self) -> None:
        self.stop_evt.set()
        self._set_running(False)
        self.file_var.set("Stopped.")
        self._append_text("Stopped.\n", replace=False)

    # ---------- Queue polling ----------
    def _poll_queue(self) -> None:
        try:
            while True:
                kind, ts, payload = self.out_q.get_nowait()

                if kind == "data":
                    temps = payload
                    ch = self._selected_channel_count()
                    labels = self._current_channel_labels(ch)

                    tlabel = ts.strftime("%H:%M:%S")
                    self.plot.push(tlabel, temps)

                    lines = [f"{ts.strftime('%Y-%m-%d %H:%M:%S')}  ({len(temps)} ch)"]
                    for i, t in enumerate(temps, 1):
                        name = labels[i - 1] if i - 1 < len(labels) else f"CH{i:02d}"
                        lines.append(f"  {i:02d} - {name}: {t:8.3f} °C")
                    self._append_text("\n".join(lines) + "\n", replace=True)

                elif kind == "status":
                    self._append_text(f"{ts.strftime('%Y-%m-%d %H:%M:%S')}  {payload}\n", replace=False)

                elif kind == "error":
                    self._append_text(f"{ts.strftime('%Y-%m-%d %H:%M:%S')}  ERROR: {payload}\n", replace=False)
                    self.stop_evt.set()
                    self._set_running(False)
                    self.file_var.set("Stopped (error).")

        except queue.Empty:
            pass

        self.after(200, self._poll_queue)

    def on_close(self) -> None:
        self.stop_evt.set()
        # persist settings on exit
        try:
            self._save_settings()
        except Exception:
            pass
        self.destroy()
