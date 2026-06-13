# main.py
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, scrolledtext, ttk
from urllib.parse import urlparse, urlunparse

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

import config as cfg
import state
from version import __version__
from api_client import ApiClient
from retry_queue import RetryQueue
from tabs.heatmap import HeatmapTab
from tabs.history import HistoryTab
from tabs.last_game import LastGameTab
from tabs.session import SessionTab

DEFAULT_REPLAY_DIR = (
    Path.home()
    / "Documents"
    / "My Games"
    / "Rocket League"
    / "TAGame"
    / "Demos"
)


class _ReplayHandler(FileSystemEventHandler):
    def __init__(self, app: "App"):
        self._app = app

    def on_created(self, event):
        if event.is_directory:
            return
        path = Path(event.src_path)
        if path.suffix.lower() == ".replay":
            threading.Thread(
                target=self._upload_when_stable, args=(path,), daemon=True
            ).start()

    def _upload_when_stable(self, path: Path) -> None:
        """Wait until the file size stops changing, then upload."""
        import time
        prev = -1
        for _ in range(10):
            try:
                size = path.stat().st_size
            except OSError:
                time.sleep(1)
                continue
            if size == prev and size > 0:
                break
            prev = size
            time.sleep(1)
        self._app.upload_file(path)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"Backflip Watcher v{__version__}")
        self.root.resizable(False, False)
        self.observer: Observer | None = None
        self.uploaded: set[str] = set()
        self.api_url = ""
        self.api_key = ""
        self.watch_dir = ""
        self._session_id: str | None = None
        self.client: ApiClient | None = None
        self._last_stats = None
        self.players: list[dict] = []
        self._player_id_by_name: dict[str, str] = {}
        self._saved_player_id = ""
        self._saved_player_name = ""
        self._release_url = ""
        self.retry_queue = RetryQueue()
        self._build_ui()
        self._load_saved_config()
        self._start_retry_timer()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        pad = {"padx": 6, "pady": 4}

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        watcher_tab = tk.Frame(self.notebook)
        self.notebook.add(watcher_tab, text="Watcher")
        self.last_game = LastGameTab(self.notebook, self)
        self.notebook.add(self.last_game.frame, text="Last Game")
        self.session_tab = SessionTab(self.notebook, self)
        self.notebook.add(self.session_tab.frame, text="Session")
        self.history_tab = HistoryTab(self.notebook, self)
        self.notebook.add(self.history_tab.frame, text="History")
        self.heatmap_tab = HeatmapTab(self.notebook, self)
        self.notebook.add(self.heatmap_tab.frame, text="Heatmap")
        f = tk.Frame(watcher_tab, padx=12, pady=10)
        f.pack(fill=tk.BOTH, expand=True)

        tk.Label(f, text="Replay folder:").grid(row=0, column=0, sticky="w", **pad)
        self._dir_var = tk.StringVar()
        tk.Entry(f, textvariable=self._dir_var, width=46).grid(row=0, column=1, **pad)
        tk.Button(f, text="Browse", command=self._browse).grid(row=0, column=2, **pad)

        tk.Label(f, text="API URL:").grid(row=1, column=0, sticky="w", **pad)
        self._url_var = tk.StringVar()
        tk.Entry(f, textvariable=self._url_var, width=46).grid(
            row=1, column=1, columnspan=2, sticky="ew", **pad
        )

        tk.Label(f, text="API key:").grid(row=2, column=0, sticky="w", **pad)
        self._key_var = tk.StringVar()
        tk.Entry(f, textvariable=self._key_var, show="*", width=46).grid(
            row=2, column=1, columnspan=2, sticky="ew", **pad
        )

        tk.Label(f, text="Session:").grid(row=3, column=0, sticky="w", **pad)
        self._session_name_var = tk.StringVar()
        tk.Entry(f, textvariable=self._session_name_var, width=25,
                 ).grid(row=3, column=1, sticky="ew", **pad)
        sess_btn_frame = tk.Frame(f)
        sess_btn_frame.grid(row=3, column=2, **pad)
        self._start_sess_btn = tk.Button(
            sess_btn_frame, text="Start", command=self._start_session, width=8
        )
        self._start_sess_btn.pack(side=tk.LEFT, padx=2)
        self._stop_sess_btn = tk.Button(
            sess_btn_frame, text="Stop", command=self._stop_session,
            state=tk.DISABLED, width=8
        )
        self._stop_sess_btn.pack(side=tk.LEFT)

        tk.Label(f, text="Player:").grid(row=4, column=0, sticky="w", **pad)
        self._player_var = tk.StringVar()
        self._player_combo = ttk.Combobox(f, textvariable=self._player_var,
                                          state="readonly", width=24)
        self._player_combo.grid(row=4, column=1, sticky="w", **pad)
        self._player_combo.bind("<<ComboboxSelected>>", self._on_player_selected)

        tk.Label(f, text="Name next replay:").grid(row=5, column=0, sticky="w", **pad)
        self._alias_var = tk.StringVar()
        # Mirror the entry to a plain attribute on the UI thread (trace fires on
        # the UI thread); upload runs on a worker thread and must not call
        # StringVar.get() (Tcl isn't thread-safe). Workers read _pending_alias.
        self._pending_alias = ""
        self._alias_var.trace_add(
            "write", lambda *_: setattr(self, "_pending_alias", self._alias_var.get())
        )
        tk.Entry(f, textvariable=self._alias_var, width=24).grid(row=5, column=1, sticky="w", **pad)

        btn_row = tk.Frame(f)
        btn_row.grid(row=6, column=0, columnspan=3, pady=6)
        self._start_btn = tk.Button(
            btn_row, text="Save & Start", command=self._start, width=14
        )
        self._start_btn.pack(side=tk.LEFT, padx=4)
        self._stop_btn = tk.Button(
            btn_row, text="Stop", command=self._stop, state=tk.DISABLED, width=10
        )
        self._stop_btn.pack(side=tk.LEFT)

        self._log_area = scrolledtext.ScrolledText(
            f, width=62, height=14, state=tk.DISABLED
        )
        self._log_area.grid(row=7, column=0, columnspan=3, pady=(6, 0))

        self._update_banner = tk.Frame(f)
        self._update_label = tk.Label(self._update_banner, fg="#0a58ca")
        self._update_label.pack(side=tk.LEFT, padx=(0, 8))
        self._update_btn = tk.Button(self._update_banner, text="Download",
                                     command=self._open_release)
        self._update_btn.pack(side=tk.LEFT)
        # gridded later by _on_update_check at row 8 (below the log at row 7)

        tk.Label(f, text="Failed uploads:").grid(row=9, column=0, sticky="w", **pad)
        self._retry_tree = ttk.Treeview(
            f, columns=("file", "attempts", "status", "error"),
            show="headings", height=4,
        )
        for c, w in (("file", 150), ("attempts", 60), ("status", 90), ("error", 180)):
            self._retry_tree.heading(c, text=c.title())
            self._retry_tree.column(c, width=w)
        self._retry_tree.grid(row=10, column=0, columnspan=3, sticky="ew", **pad)
        retry_btns = tk.Frame(f)
        retry_btns.grid(row=11, column=0, columnspan=3, sticky="w")
        tk.Button(retry_btns, text="Retry", command=self._retry_selected).pack(side=tk.LEFT, padx=2)
        tk.Button(retry_btns, text="Dismiss", command=self._dismiss_selected).pack(side=tk.LEFT)

    def _base_url(self) -> str:
        p = urlparse(self.api_url)
        return urlunparse((p.scheme, p.netloc, "", "", "", ""))

    def _browse(self) -> None:
        initial = self._dir_var.get() or str(DEFAULT_REPLAY_DIR)
        d = filedialog.askdirectory(initialdir=initial)
        if d:
            self._dir_var.set(d)

    def _load_saved_config(self) -> None:
        conf = cfg.load()
        if conf:
            self._dir_var.set(conf.watch_dir)
            self._url_var.set(conf.api_url)
            self._key_var.set(conf.api_key)
            self._saved_player_id = conf.player_id
            self._saved_player_name = conf.player_name
        elif DEFAULT_REPLAY_DIR.exists():
            self._dir_var.set(str(DEFAULT_REPLAY_DIR))

    def _refresh_client(self) -> None:
        if self.api_url and self.api_key:
            self.client = ApiClient(self._base_url(), self.api_key)

    def _load_players(self) -> None:
        if self.client is None:
            return
        self.run_async(self.client.get_players, self._on_players)

    def _on_players(self, result) -> None:
        ok, players = result
        if not ok or not isinstance(players, list):
            return
        self.players = players
        self._player_id_by_name = {p["name"]: p["id"] for p in players}
        self._player_combo["values"] = list(self._player_id_by_name)
        # pre-select the saved player
        if self._player_var.get() == "" and self._saved_player_name:
            if self._saved_player_name in self._player_id_by_name:
                self._player_var.set(self._saved_player_name)

    def _on_player_selected(self, _event=None) -> None:
        name = self._player_var.get()
        pid = self._player_id_by_name.get(name, "")
        self._saved_player_id, self._saved_player_name = pid, name
        cfg.save(cfg.Config(
            watch_dir=self._dir_var.get().strip(),
            api_url=self._url_var.get().strip(),
            api_key=self._key_var.get().strip(),
            player_id=pid, player_name=name,
        ))
        self._log(f"Player set: {name}")

    # ---------------------------------------------------------------- Actions

    def _start(self, auto: bool = False) -> None:
        watch_dir = self._dir_var.get().strip()
        api_url   = self._url_var.get().strip()
        api_key   = self._key_var.get().strip()

        if not all([watch_dir, api_url, api_key]):
            self._log("✗ All fields are required.")
            return
        if not Path(watch_dir).is_dir():
            self._log(f"✗ Folder not found: {watch_dir}")
            return

        cfg.save(cfg.Config(
            watch_dir=watch_dir, api_url=api_url, api_key=api_key,
            player_id=self._saved_player_id, player_name=self._saved_player_name,
        ))
        self.api_url   = api_url
        self.api_key   = api_key
        self.watch_dir = watch_dir
        self.uploaded  = state.load()
        self._refresh_client()
        self._load_players()

        threading.Thread(target=self._catchup, daemon=True).start()

        handler = _ReplayHandler(self)
        self.observer = Observer()
        self.observer.schedule(handler, watch_dir, recursive=False)
        self.observer.start()

        self._start_btn.config(state=tk.DISABLED)
        self._stop_btn.config(state=tk.NORMAL)
        verb = "Auto-started watching" if auto else "Watching"
        self._log(f"▶  {verb} {watch_dir}")

    def _catchup(self) -> None:
        replays = sorted(
            Path(self.watch_dir).glob("*.replay"),
            key=lambda p: p.stat().st_mtime,
        )
        pending = [p for p in replays if p.name not in self.uploaded]
        if pending:
            self.root.after(
                0, self._log, f"📂 {len(pending)} unuploaded replay(s) found, uploading…"
            )
        for path in pending:
            self.upload_file(path)

    def _stop(self) -> None:
        if self.observer:
            self.observer.stop()
            self.observer.join()
            self.observer = None
        self._start_btn.config(state=tk.NORMAL)
        self._stop_btn.config(state=tk.DISABLED)
        self._log("■  Stopped.")

    def _maybe_autostart(self) -> None:
        if self.observer is not None:   # already watching; self-defensive
            return
        conf = cfg.load()
        if cfg.is_complete(conf) and Path(conf.watch_dir).is_dir():
            self._start(auto=True)

    # ---------------------------------------------------------- Update check

    def _check_for_update(self) -> None:
        import update_check
        self.run_async(update_check.fetch_latest_release, self._on_update_check)

    def _on_update_check(self, result) -> None:
        import update_check
        tag, url = result
        if tag and url and update_check.is_newer(tag, __version__):
            self._release_url = url
            self._update_label.config(text=f"Update available: {tag}")
            self._update_banner.grid(row=8, column=0, columnspan=3, pady=(6, 0), sticky="w")

    def _open_release(self) -> None:
        import webbrowser
        if self._release_url:
            webbrowser.open(self._release_url)

    # -------------------------------------------------- Retry queue rendering

    def _refresh_retry_tree(self) -> None:
        self._retry_tree.delete(*self._retry_tree.get_children())
        for it in self.retry_queue.items():
            # max(1, …) avoids a "retry 0/3" flash right after a manual Retry
            # (which sets attempts=0 until the next attempt increments it).
            shown = max(1, it.attempts)
            status = "failed — gave up" if it.status == "failed" else f"retry {shown}/3"
            self._retry_tree.insert("", tk.END, iid=str(it.id),
                                    values=(it.name, shown, status, it.last_error))

    # ---------------------------------------------------------- run_async

    def run_async(self, fn, on_done=None):
        """Run fn() in a daemon thread; deliver its return value to on_done on the UI thread."""
        def worker():
            result = fn()
            if on_done is not None:
                self.root.after(0, on_done, result)
        threading.Thread(target=worker, daemon=True).start()

    # ---------------------------------------------------------- Session actions

    def _start_session(self) -> None:
        if not self.api_url or not self.api_key:
            self._log("✗ Save settings first before starting a session.")
            return
        name = self._session_name_var.get().strip()
        threading.Thread(target=self._do_start_session, args=(name,), daemon=True).start()

    def _do_start_session(self, name: str) -> None:
        if self.client is None:
            self.root.after(0, self._log, "✗ Save settings first before starting a session.")
            return
        ok, data = self.client.start_session(name)
        if ok:
            self.root.after(0, self._on_session_started, data["session_id"])
        else:
            self.root.after(0, self._log, f"✗ Failed to start session: {data}")

    def _on_session_started(self, session_id: str) -> None:
        self._session_id = session_id
        self._start_sess_btn.config(state=tk.DISABLED)
        self._stop_sess_btn.config(state=tk.NORMAL)
        self._log(f"▶ Session started: {session_id}")

    def _stop_session(self) -> None:
        if not self._session_id:
            return
        threading.Thread(target=self._do_stop_session, args=(self._session_id,), daemon=True).start()

    def _do_stop_session(self, session_id: str) -> None:
        if self.client is None:
            return
        ok, data = self.client.end_session(session_id)
        if ok:
            # Mutate session state on the UI thread (mirrors the session-start
            # path) so upload threads never read a half-updated _session_id.
            self.root.after(0, self._on_session_stopped)
        else:
            self.root.after(0, self._log, f"✗ Failed to end session: {data}")

    def _on_session_stopped(self) -> None:
        self._session_id = None
        self._start_sess_btn.config(state=tk.NORMAL)
        self._stop_sess_btn.config(state=tk.DISABLED)
        self._log("■ Session ended.")

    def _on_close(self) -> None:
        if self._session_id and self.client is not None:
            try:
                self.client.end_session(self._session_id)
            except Exception:
                pass
        if self.observer:
            self.observer.stop()
            self.observer.join()
        self.root.destroy()

    # ---------------------------------------------------------------- Upload

    def upload_file(self, path: Path) -> None:
        """Called from background threads — all UI updates go through root.after."""
        if self.client is None:
            self.root.after(0, self._log, f"✗  {path.name} — settings not saved")
            return
        alias = self._pending_alias.strip() or None  # plain attr — thread-safe
        ok, result = self.client.upload_replay(path, session_id=self._session_id, alias=alias)
        if ok:
            state.mark_uploaded(path.name, self.uploaded)
            self.root.after(0, self._log, f"✓  {path.name}")
            if alias:
                self.root.after(0, self._alias_var.set, "")  # one replay only
            self._last_stats = result.get("stats") if isinstance(result, dict) else None
            self.root.after(0, self.last_game.show_stats, result.get("stats") if isinstance(result, dict) else None)
            if isinstance(result, dict) and result.get("alias_error"):
                self.root.after(0, self._log, f"✗ alias: {result['alias_error']}")
        else:
            err = result.get("error", "upload failed") if isinstance(result, dict) else str(result)
            permanent = bool(result.get("permanent")) if isinstance(result, dict) else False
            self.root.after(0, self._log, f"✗  {path.name} — {err}")
            self.root.after(0, self._enqueue_failure, path, err, permanent)

    # ---------------------------------------------------------------- Logging

    def _log(self, msg: str) -> None:
        self._log_area.config(state=tk.NORMAL)
        self._log_area.insert(tk.END, msg + "\n")
        self._log_area.see(tk.END)
        self._log_area.config(state=tk.DISABLED)

    # ---------------------------------------------------------- Retry queue

    def _enqueue_failure(self, path, err, permanent) -> None:
        import time
        item = self.retry_queue.enqueue(path, err, permanent)
        if item.status == "pending":
            self._retry_next[item.id] = time.monotonic() + 60
        self._refresh_retry_tree()

    def _start_retry_timer(self) -> None:
        self._retry_next = {}  # item id -> monotonic seconds when it may retry next
        self._retry_in_flight = set()  # item ids with an upload currently running
        self._retry_tick()

    def _retry_tick(self) -> None:
        import time
        now = time.monotonic()
        for it in self.retry_queue.pending():
            if it.id in self._retry_in_flight:
                continue  # don't launch a second upload for the same item
            due = self._retry_next.get(it.id, 0)
            if now >= due:
                self._retry_next[it.id] = now + 60
                self._do_retry(it)
        self.root.after(5000, self._retry_tick)  # poll every 5s; per-item gate is 60s

    def _do_retry(self, item) -> None:
        if self.client is None:
            return
        self._retry_in_flight.add(item.id)
        def work():
            # alias=None on retries: the "name next replay" entry was consumed
            # (and cleared) by the original upload; a retry must not re-tag.
            return self.client.upload_replay(item.path, session_id=self._session_id, alias=None)
        self.run_async(work, lambda res: self._on_retry_result(item, res))

    def _on_retry_result(self, item, result) -> None:
        self._retry_in_flight.discard(item.id)
        ok, payload = result
        if ok:
            state.mark_uploaded(item.path.name, self.uploaded)
            self.retry_queue.record_result(item, ok=True)
            self._log(f"✓  {item.name} (retried)")
        else:
            err = payload.get("error", "upload failed") if isinstance(payload, dict) else str(payload)
            permanent = bool(payload.get("permanent")) if isinstance(payload, dict) else False
            self.retry_queue.record_result(item, ok=False, error=err, permanent=permanent)
        self._refresh_retry_tree()

    def _selected_retry_item(self):
        sel = self._retry_tree.selection()
        if not sel:
            return None
        return self.retry_queue.get(int(sel[0]))

    def _retry_selected(self) -> None:
        item = self._selected_retry_item()
        if item is None:
            return
        self.retry_queue.reset(item)
        self._retry_next.pop(item.id, None)  # eligible immediately
        self._refresh_retry_tree()

    def _dismiss_selected(self) -> None:
        item = self._selected_retry_item()
        if item is None:
            return
        self.retry_queue.dismiss(item)
        self._refresh_retry_tree()


def main() -> None:
    root = tk.Tk()
    app = App(root)
    root.protocol("WM_DELETE_WINDOW", app._on_close)
    root.after(0, app._maybe_autostart)
    root.after(500, app._check_for_update)
    root.mainloop()


if __name__ == "__main__":
    main()
