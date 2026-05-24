# main.py
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, scrolledtext
from urllib.parse import urlparse, urlunparse

import httpx
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

import config as cfg
import state
from uploader import upload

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
        self.root.title("Backflip Watcher")
        self.root.resizable(False, False)
        self.observer: Observer | None = None
        self.uploaded: set[str] = set()
        self.api_url = ""
        self.api_key = ""
        self.watch_dir = ""
        self._session_id: str | None = None
        self._build_ui()
        self._load_saved_config()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        pad = {"padx": 6, "pady": 4}
        f = tk.Frame(self.root, padx=12, pady=10)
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

        btn_row = tk.Frame(f)
        btn_row.grid(row=4, column=0, columnspan=3, pady=6)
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
        self._log_area.grid(row=5, column=0, columnspan=3, pady=(6, 0))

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
        elif DEFAULT_REPLAY_DIR.exists():
            self._dir_var.set(str(DEFAULT_REPLAY_DIR))

    # ---------------------------------------------------------------- Actions

    def _start(self) -> None:
        watch_dir = self._dir_var.get().strip()
        api_url   = self._url_var.get().strip()
        api_key   = self._key_var.get().strip()

        if not all([watch_dir, api_url, api_key]):
            self._log("✗ All fields are required.")
            return
        if not Path(watch_dir).is_dir():
            self._log(f"✗ Folder not found: {watch_dir}")
            return

        cfg.save(cfg.Config(watch_dir=watch_dir, api_url=api_url, api_key=api_key))
        self.api_url   = api_url
        self.api_key   = api_key
        self.watch_dir = watch_dir
        self.uploaded  = state.load()

        threading.Thread(target=self._catchup, daemon=True).start()

        handler = _ReplayHandler(self)
        self.observer = Observer()
        self.observer.schedule(handler, watch_dir, recursive=False)
        self.observer.start()

        self._start_btn.config(state=tk.DISABLED)
        self._stop_btn.config(state=tk.NORMAL)
        self._log(f"▶  Watching {watch_dir}")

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

    # ---------------------------------------------------------- Session actions

    def _start_session(self) -> None:
        if not self.api_url or not self.api_key:
            self._log("✗ Save settings first before starting a session.")
            return
        name = self._session_name_var.get().strip()
        threading.Thread(target=self._do_start_session, args=(name,), daemon=True).start()

    def _do_start_session(self, name: str) -> None:
        try:
            body = {"name": name} if name else {}
            resp = httpx.post(
                f"{self._base_url()}/session/start",
                json=body,
                headers={"X-API-Key": self.api_key},
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                self._session_id = data["session_id"]
                self.root.after(0, self._on_session_started, data["session_id"])
            elif resp.status_code == 409:
                data = resp.json()
                sid = data.get("session_id", "")
                if sid:
                    msg = f"✗ Session already active: {sid} — end it first via /backflip session end {sid} in Discord"
                else:
                    msg = f"✗ {data.get('error', 'conflict')}"
                self.root.after(0, self._log, msg)
            else:
                self.root.after(0, self._log, f"✗ Failed to start session: HTTP {resp.status_code}")
        except Exception as e:
            self.root.after(0, self._log, f"✗ Failed to start session: {e}")

    def _on_session_started(self, session_id: str) -> None:
        self._start_sess_btn.config(state=tk.DISABLED)
        self._stop_sess_btn.config(state=tk.NORMAL)
        self._log(f"▶ Session started: {session_id}")

    def _stop_session(self) -> None:
        if not self._session_id:
            return
        threading.Thread(target=self._do_stop_session, args=(self._session_id,), daemon=True).start()

    def _do_stop_session(self, session_id: str) -> None:
        try:
            resp = httpx.post(
                f"{self._base_url()}/session/end",
                json={"session_id": session_id},
                headers={"X-API-Key": self.api_key},
                timeout=10,
            )
            if resp.status_code == 200:
                self._session_id = None
                self.root.after(0, self._on_session_stopped)
            else:
                self.root.after(0, self._log, f"✗ Failed to end session: HTTP {resp.status_code}")
        except Exception as e:
            self.root.after(0, self._log, f"✗ Failed to end session: {e}")

    def _on_session_stopped(self) -> None:
        self._start_sess_btn.config(state=tk.NORMAL)
        self._stop_sess_btn.config(state=tk.DISABLED)
        self._session_id = None
        self._log("■ Session ended.")

    def _on_close(self) -> None:
        if self._session_id and self.api_url and self.api_key:
            try:
                httpx.post(
                    f"{self._base_url()}/session/end",
                    json={"session_id": self._session_id},
                    headers={"X-API-Key": self.api_key},
                    timeout=5,
                )
            except Exception:
                pass
        if self.observer:
            self.observer.stop()
            self.observer.join()
        self.root.destroy()

    # ---------------------------------------------------------------- Upload

    def upload_file(self, path: Path) -> None:
        """Called from background threads — all UI updates go through root.after."""
        ok, msg = upload(self.api_url, self.api_key, path, session_id=self._session_id)
        if ok:
            state.mark_uploaded(path.name, self.uploaded)
            self.root.after(0, self._log, f"✓  {path.name}")
        else:
            self.root.after(0, self._log, f"✗  {path.name} — {msg}")

    # ---------------------------------------------------------------- Logging

    def _log(self, msg: str) -> None:
        self._log_area.config(state=tk.NORMAL)
        self._log_area.insert(tk.END, msg + "\n")
        self._log_area.see(tk.END)
        self._log_area.config(state=tk.DISABLED)


def main() -> None:
    root = tk.Tk()
    app = App(root)
    root.protocol("WM_DELETE_WINDOW", app._on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
