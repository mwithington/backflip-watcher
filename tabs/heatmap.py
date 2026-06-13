# tabs/heatmap.py
import io
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk


class HeatmapTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook)
        self._replay_id = None
        self._id_by_name = {}
        self._photo = None  # keep a reference or Tk garbage-collects the image

        top = tk.Frame(self.frame)
        top.pack(fill=tk.X, padx=6, pady=6)
        tk.Label(top, text="Player:").pack(side=tk.LEFT)
        self._player = ttk.Combobox(top, state="readonly", width=24)
        self._player.pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="Generate", command=self._generate).pack(side=tk.LEFT)
        self._status = tk.Label(self.frame, text="Pick a replay from History.")
        self._status.pack()
        self._canvas = tk.Label(self.frame)
        self._canvas.pack(fill=tk.BOTH, expand=True)

    def set_replay(self, replay_id: str, players: list):
        """Called by History when the user picks a replay for a heatmap."""
        self._replay_id = replay_id
        self._id_by_name = {p["name"]: p["id"] for p in players}
        self._player["values"] = list(self._id_by_name)
        if not self._id_by_name:
            self._status.config(text="No players loaded — Save & Start on the Watcher tab first.")
        else:
            self._status.config(text="Pick a player and click Generate.")

    def _generate(self):
        name = self._player.get()
        if not self._replay_id or not name or self.app.client is None:
            return
        player_id = self._id_by_name.get(name)
        if not player_id:
            return
        self._status.config(text="Generating…")
        self.app.run_async(
            lambda: self.app.client.get_heatmap(self._replay_id, player_id),
            self._on_png,
        )

    def _on_png(self, result):
        ok, data = result
        if not ok:
            self._status.config(text=f"couldn't load — {data}")
            return
        try:
            img = Image.open(io.BytesIO(data))
            self._photo = ImageTk.PhotoImage(img)
        except Exception as e:
            self._status.config(text=f"couldn't render image — {e}")
            return
        self._canvas.config(image=self._photo)
        self._status.config(text="")
