import tkinter as tk
from tkinter import scrolledtext, ttk


class SessionTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook)
        self._sessions = []          # list of {id, name, ...}
        self._session_by_label = {}  # combobox label -> session id

        top = tk.Frame(self.frame)
        top.pack(fill=tk.X, padx=6, pady=6)
        tk.Label(top, text="Session:").pack(side=tk.LEFT)
        self._session_combo = ttk.Combobox(top, state="readonly", width=28)
        self._session_combo.pack(side=tk.LEFT, padx=4)
        tk.Label(top, text="Player:").pack(side=tk.LEFT)
        self._player_combo = ttk.Combobox(top, state="readonly", width=18)
        self._player_combo.pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="Refresh", command=self.refresh).pack(side=tk.LEFT, padx=2)
        tk.Button(top, text="Load stats", command=self._load_stats).pack(side=tk.LEFT)

        self._status = tk.Label(self.frame, text="Click Refresh to load sessions.")
        self._status.pack(anchor="w", padx=6)
        self._text = scrolledtext.ScrolledText(
            self.frame, width=60, height=18, state=tk.DISABLED, font=("Courier New", 9)
        )
        self._text.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

    # ---- sessions ----
    def refresh(self):
        if self.app.client is None:
            self._status.config(text="Save settings first.")
            return
        self._status.config(text="Loading sessions…")
        self._fill_players()
        self.app.run_async(self.app.client.get_sessions, self._on_sessions)

    def _fill_players(self):
        names = [p["name"] for p in self.app.players]
        self._player_id_by_name = {p["name"]: p["id"] for p in self.app.players}
        self._player_combo["values"] = names
        if self.app._saved_player_name in self._player_id_by_name:
            self._player_combo.set(self.app._saved_player_name)

    def _on_sessions(self, result):
        ok, sessions = result
        if not ok or not isinstance(sessions, list):
            self._status.config(text=f"couldn't load sessions — {sessions}")
            return
        self._sessions = sessions
        self._session_by_label = {}
        labels = []
        for s in sessions:
            label = f"{s.get('name')}  ({s.get('replay_count', 0)})"
            self._session_by_label[label] = s["id"]
            labels.append(label)
        self._session_combo["values"] = labels
        self._status.config(text=f"{len(labels)} session(s). Pick one and Load stats.")

    # ---- stats ----
    def _load_stats(self):
        if self.app.client is None:
            return
        label = self._session_combo.get()
        pname = self._player_combo.get()
        sid = self._session_by_label.get(label)
        pid = getattr(self, "_player_id_by_name", {}).get(pname)
        if not sid or not pid:
            self._status.config(text="Pick a session and a player.")
            return
        self._status.config(text="Loading stats…")
        self.app.run_async(
            lambda: self.app.client.get_session_stats(sid, pid), self._on_stats
        )

    def _on_stats(self, result):
        ok, body = result
        if not ok or not isinstance(body, dict):
            self._status.config(text=f"couldn't load stats — {body}")
            return
        self._status.config(text="")
        n = body.get("replay_count", 0)
        wins = body.get("wins", 0)
        losses = body.get("losses", 0)
        draws = body.get("draws", 0)
        lines = [
            f"Replays: {n}",
            f"Record:  {wins}W {losses}L {draws}D",
            "",
        ]
        for k, v in (body.get("stats") or {}).items():
            lines.append(f"{k:<24} {v}")
        self._set("\n".join(lines))

    def _set(self, text):
        self._text.config(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.insert(tk.END, text)
        self._text.config(state=tk.DISABLED)
