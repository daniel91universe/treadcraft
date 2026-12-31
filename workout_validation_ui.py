"""Nonmodal details for the editor's committed-workout findings."""

import tkinter as tk
from tkinter import ttk


class ValidationDetails(tk.Toplevel):
    def __init__(self, parent, colors, font_family, go_to_item):
        super().__init__(parent)
        self.title("Workout Validation")
        self.transient(parent)
        self.bind("<Escape>", self.close)
        panel = ttk.Frame(self, padding=12)
        panel.pack(fill="both", expand=True)

        listing = ttk.Frame(panel)
        listing.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(listing)
        scrollbar.pack(side="right", fill="y")
        self.issue_list = tk.Listbox(
            listing, height=6, width=58, exportselection=False,
            bg=colors["input"], fg=colors["foreground"],
            selectbackground=colors["selected"], selectforeground=colors["foreground"],
            highlightbackground=colors["border"], highlightcolor=colors["accent"],
            font=(font_family, 10), yscrollcommand=scrollbar.set,
        )
        self.issue_list.pack(fill="both", expand=True)
        scrollbar.configure(command=self.issue_list.yview)

        self.message = ttk.Label(panel, anchor="nw")
        self.message.pack(fill="x", pady=(8, 8))
        self.message.bind("<Configure>", self.wrap_message)
        controls = ttk.Frame(panel)
        controls.pack(fill="x")
        ttk.Button(controls, text="Close", command=self.destroy,
                   style="Secondary.TButton").pack(side="right")
        self.go_button = ttk.Button(controls, text="Go to item", command=self.go_to_selection)
        self.go_button.pack(side="right", padx=(0, 8))
        self.go_to_item = go_to_item
        self.issue_list.bind("<<ListboxSelect>>", self.show_selection)
        self.issue_list.bind("<Return>", self.go_to_selection)
        self.issue_list.focus_set()

    def set_findings(self, findings):
        self.findings = findings
        self.issue_list.delete(0, "end")
        self.issue_list.insert("end", *(label for label, _, _ in findings))
        if findings:
            self.issue_list.selection_set(0)
            self.issue_list.activate(0)
        self.show_selection()

    def show_selection(self, event=None):
        selection = self.issue_list.curselection()
        if selection:
            _, message, target = self.findings[selection[0]]
        else:
            message, target = "No findings.", None
        self.message.configure(text=message)
        self.go_button.configure(state="normal" if target else "disabled")

    def go_to_selection(self, event=None):
        selection = self.issue_list.curselection()
        if selection:
            target = self.findings[selection[0]][2]
            if target:
                self.go_to_item(target)

    def wrap_message(self, event):
        self.message.configure(wraplength=event.width)

    def close(self, event=None):
        self.destroy()
        return "break"
