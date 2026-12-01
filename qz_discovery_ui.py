"""Tk adapter: bounded discovery worker communicates only through a queue."""
import asyncio
from queue import Empty, SimpleQueue
from threading import Event, Thread
import tkinter as tk
from tkinter import font as tkfont, ttk

from qz_discovery import discover


class DiscoveryControls:
    def __init__(self, app, panel, *, button=None):
        self.app = app
        self.services = ()
        self.dialog = None
        self.closed = False
        self.cancel = None
        self.queue = SimpleQueue()
        self.generation = 0
        self.status = tk.StringVar(master=app.root, value="Searching for QZ…")
        self.button = button if button is not None else app.make_button(
            panel, text="QZ Devices", role="Secondary")
        self.button.configure(command=self.open)
        if button is None:
            self.button.grid(row=1, column=5, sticky="e")
        app.root.bind("<Destroy>", self.on_destroy, add="+")
        app.root.after(250, self.search)

    def on_destroy(self, event):
        if event.widget is self.app.root:
            self.closed = True
            if self.cancel:
                self.cancel.set()

    def search(self):
        if self.closed or self.cancel is not None:
            return
        self.generation += 1
        generation = self.generation
        self.services = ()
        self.render()
        self.status.set("Searching for QZ on this LAN…")
        self.cancel = cancel = Event()

        def work():
            try:
                asyncio.run(discover(cancel=cancel, emit=lambda found: self.queue.put((generation, "devices", found))))
                self.queue.put((generation, "done", None))
            except Exception as error:
                self.queue.put((generation, "error", str(error)))
        Thread(target=work, daemon=True).start()
        self.app.root.after(50, self.poll)

    def poll(self):
        if self.closed:
            return
        finished = False
        while True:
            try:
                generation, kind, value = self.queue.get_nowait()
            except Empty:
                break
            if generation != self.generation:
                continue
            if kind == "devices":
                self.services = value
                self.render()
                self.status.set(f"{len(value)} QZ service(s) discovered. Select one to verify its identity.")
            else:
                finished = True
                self.cancel = None
                if kind == "error":
                    self.status.set(f"Discovery unavailable: {value} Keep QZ open and check the LAN connection.")
                elif not self.services:
                    self.status.set("No QZ found or resolved. Keep QZ open and check the LAN, then search again.")
                else:
                    self.status.set("Search finished. Discovery alone does not verify a QZ connection.")
        if not finished:
            self.app.root.after(50, self.poll)

    def render(self):
        if self.dialog is None:
            return
        for item in self.listbox.get_children():
            self.listbox.delete(item)
        for index, service in enumerate(self.services):
            name = service.name.removesuffix("._qzws._tcp.local.")
            name = "".join(c if c.isprintable() else " " for c in name)[:128]
            warning = " [TXT incomplete]" if service.warning else ""
            self.listbox.insert("", "end", iid=str(index),
                                values=(name + warning, ', '.join(service.endpoints)))
        self.show_selection_details()

    def show_selection_details(self, event=None):
        selected = self.listbox.selection()
        if selected and int(selected[0]) < len(self.services):
            service = self.services[int(selected[0])]
            name = service.name.removesuffix("._qzws._tcp.local.")
            name = "".join(c if c.isprintable() else " " for c in name)
            details = "\n".join((name, *service.endpoints))
        else:
            details = "Select a service to read its full name and address(es)."
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", details)
        self.details.configure(state="disabled")

    def connect(self):
        if self.app.qz_result is not None:
            self.status.set("Wait for the current QZ operation to finish.")
            return
        selected = self.listbox.selection()
        if selected and int(selected[0]) < len(self.services):
            self.app.connect_discovered_qz(self.services[int(selected[0])])
            self.close()

    def close(self):
        if self.cancel:
            self.cancel.set()
        if self.dialog is not None:
            self.dialog.destroy()
            self.dialog = None

    def open(self):
        if self.dialog is not None:
            self.dialog.lift()
            return
        dialog = self.dialog = tk.Toplevel(self.app.root)
        dialog.title("QZ devices on your LAN")
        dialog.transient(self.app.root)
        self.app.set_windows_icons(dialog)
        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, textvariable=self.status, wraplength=500).pack(fill="x")
        self.listbox = ttk.Treeview(frame, columns=("service", "endpoint"),
                                    show="headings", height=5, selectmode="browse")
        style = ttk.Style(dialog)
        heading_font = tkfont.Font(root=dialog, font=style.lookup("Treeview.Heading", "font"))
        heading_padding = int(dialog.tk.splitlist(style.lookup("Treeview.Heading", "padding"))[0])
        headings = {"service": "QZ service (unverified)",
                    "endpoint": "IPv4 WebSocket endpoint(s)"}
        widths = {column: heading_font.measure(label) + 2 * heading_padding + 8
                  for column, label in headings.items()}
        widths["endpoint"] = max(330, widths["endpoint"])
        for column, label in headings.items():
            self.listbox.heading(column, text=label)
            self.listbox.column(column, width=widths[column],
                                minwidth=widths[column], stretch=True)
        dialog.minsize(sum(widths.values()) + 28, 0)
        self.listbox.pack(fill="both", expand=True, pady=8)
        ttk.Label(frame, text="Selected service and address(es) — select to copy; scroll for more:").pack(fill="x")
        self.details = tk.Text(frame, height=2, width=1, wrap="char",
                               font=style.lookup("Treeview", "font"),
                               background=self.app.colors["input"],
                               foreground=self.app.colors["foreground"],
                               selectbackground=self.app.colors["selected"],
                               relief="flat", borderwidth=0, highlightthickness=0,
                               padx=7, pady=4)
        self.details.pack(fill="x", pady=(0, 8))
        self.listbox.bind("<<TreeviewSelect>>", self.show_selection_details)
        actions = ttk.Frame(frame)
        actions.pack(fill="x")
        self.app.make_button(actions, text="Search again", role="Secondary", command=self.search).pack(side="left")
        self.app.make_button(actions, text="Connect to selected QZ", command=self.connect).pack(side="left", padx=8)
        self.app.make_button(actions, text="Close", role="Secondary", command=self.close).pack(side="right")
        ttk.Label(frame, text="Discovered services are unverified. Connect checks QZ identity; it does not send a workout.",
                  wraplength=500).pack(fill="x", pady=(8, 0))
        self.render()
        dialog.protocol("WM_DELETE_WINDOW", self.close)
        dialog.bind("<Escape>", lambda event: self.close())
        self.search()
