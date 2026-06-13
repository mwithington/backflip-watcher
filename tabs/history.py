# tabs/history.py
import tkinter as tk
from tkinter import simpledialog, ttk

import bridge


class HistoryTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook)
        self._rows = []  # parallel to tree items: list of replay dicts

        top = tk.Frame(self.frame)
        top.pack(fill=tk.X, padx=6, pady=6)
        tk.Button(top, text="Refresh", command=self.refresh).pack(side=tk.LEFT)
        tk.Button(top, text="View stats", command=self._view_stats).pack(side=tk.LEFT, padx=2)
        tk.Button(top, text="Heatmap", command=self._heatmap).pack(side=tk.LEFT, padx=2)
        tk.Button(top, text="Rename", command=self._rename).pack(side=tk.LEFT, padx=2)
        self._status = tk.Label(top, text="")
        self._status.pack(side=tk.LEFT, padx=8)

        cols = ("alias", "map", "result", "date")
        self._tree = ttk.Treeview(self.frame, columns=cols, show="headings", height=14)
        for c, w in (("alias", 140), ("map", 160), ("result", 70), ("date", 110)):
            self._tree.heading(c, text=c.title())
            self._tree.column(c, width=w)
        self._tree.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

    def refresh(self):
        if self.app.client is None:
            self._status.config(text="Save settings first.")
            return
        self._status.config(text="Loading…")
        pid = self.app._saved_player_id or ""
        self.app.run_async(
            lambda: self.app.client.get_replays(player_id=pid), self._on_replays
        )

    def _on_replays(self, result):
        ok, replays = result
        if not ok or not isinstance(replays, list):
            self._status.config(text=f"couldn't load — {replays}")
            return
        self._rows = replays
        self._tree.delete(*self._tree.get_children())
        for r in replays:
            raw_date = r.get("match_date") or r.get("created_at") or ""
            date = str(raw_date)[:10] if raw_date else ""
            result_txt = bridge.result_for_team(r.get("winner"), r.get("player_team")) or ""
            self._tree.insert("", tk.END, values=(
                r.get("alias") or "", r.get("map_name") or "", result_txt, date
            ))
        self._status.config(text=f"{len(replays)} replay(s)")

    def _selected_row(self):
        sel = self._tree.selection()
        if not sel:
            self._status.config(text="Select a replay first.")
            return None
        idx = self._tree.index(sel[0])
        return self._rows[idx] if 0 <= idx < len(self._rows) else None

    def _view_stats(self):
        row = self._selected_row()
        if not row or self.app.client is None:
            return
        rid = row["id"]
        self._status.config(text="Loading stats…")
        def on_done(res):
            ok, stats = res
            if not ok:
                self._status.config(text=f"couldn't load — {stats}")
                return
            self._status.config(text="")
            self.app.last_game.show_stats(stats)
            self.app.notebook.select(self.app.last_game.frame)
        self.app.run_async(lambda: self.app.client.get_replay_stats(rid), on_done)

    def _heatmap(self):
        row = self._selected_row()
        if not row:
            return
        heatmap_tab = getattr(self.app, "heatmap_tab", None)
        if heatmap_tab is None:
            self._status.config(text="Heatmap tab unavailable.")
            return
        heatmap_tab.set_replay(row["id"], self.app.players)
        self.app.notebook.select(heatmap_tab.frame)

    def _rename(self):
        row = self._selected_row()
        if not row or self.app.client is None:
            return
        rid = row["id"]
        new = simpledialog.askstring("Rename replay", "New alias (blank to cancel):",
                                     parent=self.frame)
        if not new:
            return
        new = new.strip()
        if not new:
            return
        def on_done(res):
            ok, body = res
            if ok:
                self._status.config(text=f"Renamed to {new}")
                self.refresh()
            else:
                self._status.config(text=f"rename failed — {body}")
        self.app.run_async(lambda: self.app.client.set_alias(rid, new), on_done)
