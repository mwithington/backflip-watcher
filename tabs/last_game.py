# tabs/last_game.py
import tkinter as tk
from tkinter import scrolledtext

import stats_format


class LastGameTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook)
        self._text = scrolledtext.ScrolledText(
            self.frame, width=72, height=22, state=tk.DISABLED,
            font=("Courier New", 9),
        )
        self._text.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.show_placeholder()

    def show_placeholder(self, msg="No game yet — upload a replay."):
        self._set(msg)

    def show_stats(self, stats: dict):
        if not stats:
            self.show_placeholder("stats unavailable — update the bot.")
            return
        parts = [stats_format.header_line(stats), ""]
        for team, label in (("blue", "🔵 Blue"), ("orange", "🟠 Orange")):
            block = stats_format.team_block(stats, team)
            if block != "(no players)":
                parts += [label, block, ""]
        self._set("\n".join(parts))

    def _set(self, text: str):
        self._text.config(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.insert(tk.END, text)
        self._text.config(state=tk.DISABLED)
