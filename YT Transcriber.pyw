"""
YT Transcriber — Paste YouTube links, get organized transcripts.
Double-click to run. No server, no terminal.

Requires: yt-dlp, ffmpeg, ffprobe, groq (pip), customtkinter (pip)
Set GROQ_API_KEY as a system environment variable.
"""

import os
import sys
import glob
import subprocess
import math
import threading
import time
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
from groq import Groq

# ─── Config ───────────────────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
MAX_FILE_SIZE = 24 * 1024 * 1024
CHUNK_MINUTES = 15

ctk.set_appearance_mode("dark")

# ─── Palette — warm zinc + amber ─────────────────────────────────────────────
BG        = "#09090B"
SURFACE   = "#18181B"
SURFACE_2 = "#1F1F23"
INPUT_BG  = "#0F0F12"
BORDER    = "#27272A"
BORDER_LT = "#3F3F46"

AMBER     = "#E6A520"
AMBER_HVR = "#CA8A04"
AMBER_DIM = "#422006"

TXT       = "#FAFAFA"
TXT_2     = "#A1A1AA"
TXT_3     = "#71717A"
TXT_4     = "#52525B"

GREEN     = "#4ADE80"
RED       = "#F87171"
YELLOW    = "#FBBF24"


# ─── Helpers ──────────────────────────────────────────────────────────────────
def get_duration(filepath):
    r = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", filepath],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    )
    return float(r.stdout.strip())


def split_audio(filepath, mp3_folder):
    dur = get_duration(filepath)
    chunk_s = CHUNK_MINUTES * 60
    n = math.ceil(dur / chunk_s)
    stem = Path(filepath).stem
    chunks = []
    for i in range(n):
        cp = os.path.join(mp3_folder, f"_chunk_{stem}_{i:03d}.mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-i", filepath,
             "-ss", str(i * chunk_s), "-t", str(chunk_s),
             "-c", "copy", cp],
            capture_output=True, creationflags=NO_WINDOW,
        )
        chunks.append(cp)
    return chunks


def expand_playlists(links, log_fn):
    expanded = []
    for link in links:
        if "list=" in link:
            try:
                result = subprocess.run(
                    ["yt-dlp", "--flat-playlist",
                     "--cookies", os.path.join(ROOT, "www.youtube.com_cookies.txt"),
                     "--remote-components", "ejs:github",
                     "--print", "url", link],
                    capture_output=True, text=True, timeout=120,
                    creationflags=NO_WINDOW,
                )
                urls = [u.strip() for u in result.stdout.strip().splitlines()
                        if u.strip() and u.strip() != "NA"]
                if urls:
                    log_fn(f"Playlist: {len(urls)} videos from {link}", "info")
                    expanded.extend(urls)
                else:
                    expanded.append(link)
            except Exception:
                expanded.append(link)
        else:
            expanded.append(link)
    return expanded


def transcribe_one(client, filepath):
    with open(filepath, "rb") as f:
        t = client.audio.transcriptions.create(
            file=(os.path.basename(filepath), f.read()),
            model="whisper-large-v3",
            language="en",
            response_format="text",
        )
    return t if isinstance(t, str) else str(t)


# ─── App ──────────────────────────────────────────────────────────────────────
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("YT Transcriber")
        self.geometry("860x800")
        self.minsize(640, 560)
        self.configure(fg_color=BG)

        self._stop_flag = threading.Event()
        self._running = False
        self.success_count = 0
        self.fail_count = 0
        self.start_time = None

        self._build()

    def _build(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=3)
        self.grid_rowconfigure(2, weight=4)

        # ══════════════════════════════════════════════════════════════════
        #  HEADER BAR
        # ══════════════════════════════════════════════════════════════════
        header = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=0, height=52)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            header, text="▶",
            font=("Segoe UI", 16), text_color=AMBER
        ).grid(row=0, column=0, padx=(20, 6), pady=14)

        ctk.CTkLabel(
            header, text="YT Transcriber",
            font=("Segoe UI Semibold", 15), text_color=TXT, anchor="w"
        ).grid(row=0, column=1, sticky="w")

        self.status_pill = ctk.CTkLabel(
            header, text="• Ready",
            font=("Segoe UI", 11), text_color=TXT_4
        )
        self.status_pill.grid(row=0, column=2, padx=(0, 20))

        ctk.CTkFrame(self, fg_color=AMBER, height=1, corner_radius=0).grid(
            row=0, column=0, sticky="sew"
        )

        # ══════════════════════════════════════════════════════════════════
        #  INPUT CARD
        # ══════════════════════════════════════════════════════════════════
        input_card = ctk.CTkFrame(
            self, fg_color=SURFACE, corner_radius=12,
            border_color=BORDER, border_width=1
        )
        input_card.grid(row=1, column=0, padx=20, pady=(16, 8), sticky="nsew")
        input_card.grid_columnconfigure(0, weight=1)
        input_card.grid_rowconfigure(3, weight=1)

        # Output Folder label
        ctk.CTkLabel(
            input_card, text="Output Folder",
            font=("Segoe UI", 11), text_color=TXT_3, anchor="w"
        ).grid(row=0, column=0, padx=20, pady=(18, 0), sticky="w")

        # Folder entry + Browse button row
        folder_row = ctk.CTkFrame(input_card, fg_color="transparent")
        folder_row.grid(row=1, column=0, padx=20, pady=(6, 0), sticky="ew")
        folder_row.grid_columnconfigure(0, weight=1)

        self.topic_entry = ctk.CTkEntry(
            folder_row, placeholder_text="Browse or type a folder name",
            height=40, font=("Segoe UI", 13),
            fg_color=INPUT_BG, border_color=BORDER, border_width=1,
            text_color=TXT, placeholder_text_color=TXT_4, corner_radius=8
        )
        self.topic_entry.grid(row=0, column=0, sticky="ew")

        ctk.CTkButton(
            folder_row, text="Browse",
            width=90, height=40, font=("Segoe UI", 13),
            fg_color=SURFACE_2, hover_color=BORDER,
            text_color=TXT_2, corner_radius=8,
            border_color=BORDER, border_width=1,
            command=self._browse_folder
        ).grid(row=0, column=1, padx=(8, 0))

        # Links label
        lbl_frame = ctk.CTkFrame(input_card, fg_color="transparent")
        lbl_frame.grid(row=2, column=0, padx=20, pady=(14, 0), sticky="ew")
        ctk.CTkLabel(
            lbl_frame, text="YouTube Links",
            font=("Segoe UI", 11), text_color=TXT_3, anchor="w"
        ).pack(side="left")
        ctk.CTkLabel(
            lbl_frame, text="one per line · playlists auto-expand",
            font=("Segoe UI", 10), text_color=TXT_4, anchor="e"
        ).pack(side="right")

        # Links textbox
        self.links_box = ctk.CTkTextbox(
            input_card, font=("Cascadia Mono", 12),
            fg_color=INPUT_BG, border_color=BORDER, border_width=1,
            text_color=TXT, corner_radius=8
        )
        self.links_box.grid(row=3, column=0, padx=20, pady=(6, 0), sticky="nsew")

        # Action row
        action = ctk.CTkFrame(input_card, fg_color="transparent")
        action.grid(row=4, column=0, padx=20, pady=(14, 0), sticky="ew")
        action.grid_columnconfigure(2, weight=1)

        self.go_btn = ctk.CTkButton(
            action, text="▶  Start",
            width=140, height=40, font=("Segoe UI Semibold", 13),
            fg_color=AMBER, hover_color=AMBER_HVR, text_color="#000000",
            corner_radius=8, command=self._on_go
        )
        self.go_btn.grid(row=0, column=0)

        self.stop_btn = ctk.CTkButton(
            action, text="■  Stop",
            width=100, height=40, font=("Segoe UI", 13),
            fg_color=SURFACE_2, hover_color=BORDER,
            text_color=TXT_3, corner_radius=8,
            border_color=BORDER, border_width=1,
            command=self._on_stop, state="disabled"
        )
        self.stop_btn.grid(row=0, column=1, padx=(10, 0))

        self.stat_label = ctk.CTkLabel(
            action, text="",
            font=("Cascadia Mono", 11), text_color=TXT_3, anchor="e"
        )
        self.stat_label.grid(row=0, column=2, sticky="e")

        # Progress row
        prog = ctk.CTkFrame(input_card, fg_color="transparent")
        prog.grid(row=5, column=0, padx=20, pady=(12, 18), sticky="ew")
        prog.grid_columnconfigure(0, weight=1)

        self.progress = ctk.CTkProgressBar(
            prog, height=4, corner_radius=2,
            fg_color=BORDER, progress_color=AMBER
        )
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 12))
        self.progress.set(0)

        self.pct_label = ctk.CTkLabel(
            prog, text="",
            font=("Cascadia Mono", 10, "bold"), text_color=TXT_4, width=36
        )
        self.pct_label.grid(row=0, column=1)

        # ══════════════════════════════════════════════════════════════════
        #  OUTPUT CARD
        # ══════════════════════════════════════════════════════════════════
        output_card = ctk.CTkFrame(
            self, fg_color=SURFACE, corner_radius=12,
            border_color=BORDER, border_width=1
        )
        output_card.grid(row=2, column=0, padx=20, pady=(8, 20), sticky="nsew")
        output_card.grid_columnconfigure(0, weight=1)
        output_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            output_card, text="Output",
            font=("Segoe UI", 11), text_color=TXT_3, anchor="w"
        ).grid(row=0, column=0, padx=20, pady=(14, 0), sticky="w")

        self.log_box = ctk.CTkTextbox(
            output_card, font=("Cascadia Mono", 11),
            fg_color=INPUT_BG, border_color=BORDER, border_width=1,
            text_color=TXT_2, corner_radius=8, state="disabled"
        )
        self.log_box.grid(row=1, column=0, padx=20, pady=(8, 18), sticky="nsew")

        self.log_box._textbox.tag_config("ok",   foreground=GREEN)
        self.log_box._textbox.tag_config("err",  foreground=RED)
        self.log_box._textbox.tag_config("warn", foreground=YELLOW)
        self.log_box._textbox.tag_config("info", foreground=TXT_2)
        self.log_box._textbox.tag_config("dim",  foreground=TXT_4)

    # ── Browse ────────────────────────────────────────────────────────────
    def _browse_folder(self):
        chosen = filedialog.askdirectory(title="Choose output folder")
        if chosen:
            self.topic_entry.delete(0, "end")
            self.topic_entry.insert(0, chosen)

    # ── Logging ───────────────────────────────────────────────────────────
    def log(self, msg, level="info"):
        tag_map = {"success": "ok", "error": "err", "warning": "warn",
                   "info": "info", "dim": "dim"}
        tag = tag_map.get(level, "info")
        self.log_box.configure(state="normal")
        self.log_box._textbox.insert("end", msg + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _update_stats(self):
        parts = []
        if self.success_count:
            parts.append(f"✓ {self.success_count}")
        if self.fail_count:
            parts.append(f"✗ {self.fail_count}")
        if self.start_time:
            elapsed = int(time.time() - self.start_time)
            m, s = divmod(elapsed, 60)
            parts.append(f"{m:02d}:{s:02d}")
        self.stat_label.configure(text="   ".join(parts))

    def _set_progress(self, pct):
        self.progress.set(pct)
        self.pct_label.configure(text=f"{int(pct * 100)}%")

    # ── Controls ──────────────────────────────────────────────────────────
    def _on_go(self):
        path = self.topic_entry.get().strip()
        raw = self.links_box.get("1.0", "end").strip()

        if not path:
            self.log("Select an output folder.", "error")
            return
        if not raw:
            self.log("Paste at least one YouTube link.", "error")
            return

        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            self.log("GROQ_API_KEY not set.", "error")
            return

        output_dir = path if os.path.isabs(path) else os.path.join(ROOT, path)
        links = [l.strip() for l in raw.splitlines() if l.strip()]
        self.success_count = 0
        self.fail_count = 0
        self.start_time = time.time()
        self._stop_flag.clear()
        self._running = True

        self.go_btn.configure(state="disabled", fg_color=AMBER_DIM, text_color=TXT_4)
        self.stop_btn.configure(state="normal", text_color=RED)
        self.status_pill.configure(text="• Working", text_color=AMBER)
        self._set_progress(0)
        self._update_stats()

        threading.Thread(
            target=self._pipeline, args=(output_dir, links, api_key), daemon=True
        ).start()

    def _on_stop(self):
        if self._running:
            self._stop_flag.set()
            self.log("Stopping after current video...", "warning")
            self.stop_btn.configure(state="disabled", text_color=TXT_4)
            self.status_pill.configure(text="• Stopping", text_color=RED)

    def _finish(self):
        self._running = False
        elapsed = int(time.time() - self.start_time) if self.start_time else 0
        m, s = divmod(elapsed, 60)
        self._set_progress(1.0)
        self._update_stats()

        stopped = self._stop_flag.is_set()
        if stopped:
            self.log(
                f"\nStopped.  {self.success_count} saved, "
                f"{self.fail_count} failed  ({m}m {s}s)", "warning")
            self.status_pill.configure(text="• Stopped", text_color=RED)
        else:
            self.log(
                f"\nDone.  {self.success_count} saved, "
                f"{self.fail_count} failed  ({m}m {s}s)", "success")
            self.status_pill.configure(text="• Done", text_color=GREEN)

        self.go_btn.configure(
            state="normal", fg_color=AMBER, text_color="#000000")
        self.stop_btn.configure(state="disabled", text_color=TXT_4)

    # ── Pipeline ──────────────────────────────────────────────────────────
    def _pipeline(self, output_dir, links, api_key):
        mp3_dir = os.path.join(output_dir, "MP3s")
        txt_dir = os.path.join(output_dir, "Transcripts")
        os.makedirs(mp3_dir, exist_ok=True)
        os.makedirs(txt_dir, exist_ok=True)

        self.log("Expanding playlists...", "dim")
        links = expand_playlists(links, self.log)
        total = len(links)
        self.log(f"{total} video(s) to process.", "info")
        client = Groq(api_key=api_key)

        for i, link in enumerate(links, 1):
            if self._stop_flag.is_set():
                break

            self._set_progress((i - 1) / total)
            self._update_stats()

            # Download
            self.log(f"[{i}/{total}] {link}", "info")
            try:
                before = set(glob.glob(os.path.join(mp3_dir, "*.mp3")))

                result = subprocess.run(
                    ["yt-dlp", "-x", "--audio-format", "mp3",
                     "--no-playlist",
                     "--cookies", os.path.join(ROOT, "www.youtube.com_cookies.txt"),
                     "--remote-components", "ejs:github",
                     "--print", "after_move:filepath",
                     "-o", os.path.join(mp3_dir, "%(title)s.%(ext)s"),
                     link],
                    capture_output=True, text=True, timeout=300,
                    creationflags=NO_WINDOW,
                )
                mp3_path = (result.stdout.strip().splitlines()[-1]
                            if result.stdout.strip() else None)

                if not mp3_path or not os.path.exists(mp3_path):
                    after = set(glob.glob(os.path.join(mp3_dir, "*.mp3")))
                    new = [f for f in (after - before)
                           if not os.path.basename(f).startswith("_chunk_")]
                    mp3_path = new[0] if new else None

                if not mp3_path or not os.path.exists(mp3_path):
                    self.fail_count += 1
                    stderr = result.stderr.strip() if result.stderr else ""
                    if stderr:
                        err_lines = [l for l in stderr.splitlines()
                                     if "ERROR" in l]
                        err_msg = (err_lines[-1] if err_lines
                                   else stderr.splitlines()[-1])
                        self.log(f"  FAILED: {err_msg}", "error")
                    else:
                        self.log(f"  FAILED (no error details)", "error")
                    continue

                name = os.path.basename(mp3_path)
                self.log(f"  ✓ {name}", "success")

            except Exception as e:
                self.fail_count += 1
                self.log(f"  Download error: {e}", "error")
                continue

            if self._stop_flag.is_set():
                break

            # Transcribe
            txt_name = os.path.splitext(name)[0] + ".txt"
            txt_path = os.path.join(txt_dir, txt_name)

            if os.path.exists(txt_path) and os.path.getsize(txt_path) > 0:
                self.success_count += 1
                self.log(f"  Already transcribed, skipping.", "dim")
                continue

            file_size = os.path.getsize(mp3_path)
            self.log(
                f"  Transcribing ({file_size / 1024 / 1024:.1f} MB)...", "dim")

            try:
                if file_size > MAX_FILE_SIZE:
                    chunks = split_audio(mp3_path, mp3_dir)
                    self.log(f"  Split into {len(chunks)} chunks", "dim")
                    parts = []
                    for ci, chunk in enumerate(chunks, 1):
                        if self._stop_flag.is_set():
                            for c in chunks[ci - 1:]:
                                if os.path.exists(c):
                                    os.remove(c)
                            break
                        self.log(f"  Chunk {ci}/{len(chunks)}...", "dim")
                        text = transcribe_one(client, chunk)
                        parts.append(text.strip())
                        os.remove(chunk)
                    else:
                        transcript = "\n\n".join(parts)
                        with open(txt_path, "w", encoding="utf-8") as f:
                            f.write(transcript.strip())
                        self.success_count += 1
                        self.log(f"  ✓ Saved: {txt_name}", "success")
                    if self._stop_flag.is_set():
                        break
                else:
                    transcript = transcribe_one(client, mp3_path)
                    with open(txt_path, "w", encoding="utf-8") as f:
                        f.write(transcript.strip()
                                if isinstance(transcript, str)
                                else str(transcript).strip())
                    self.success_count += 1
                    self.log(f"  ✓ Saved: {txt_name}", "success")

            except Exception as e:
                self.fail_count += 1
                self.log(f"  Transcribe error: {e}", "error")
                for c in glob.glob(os.path.join(mp3_dir, "_chunk_*.mp3")):
                    os.remove(c)

        self.log(f"Output: {txt_dir}", "info")
        self._finish()


if __name__ == "__main__":
    App().mainloop()
