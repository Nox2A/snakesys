"""
SnakeSys — Tkinter GUI for the local pentesting practice lab.
"""

import os
import sys
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog
import webbrowser
import socket
import math
import time

# ---------------------------------------------------------------------------
# Font config — use Hack if available, else fallback
# ---------------------------------------------------------------------------
FONT = "Hack"
FONT_HEAD = (FONT, 18, "bold")
FONT_SUB = (FONT, 10)
FONT_BODY = (FONT, 9)
FONT_BTN = (FONT, 10, "bold")
FONT_BTN_SM = (FONT, 9)
FONT_MONO = (FONT, 9)
FONT_CARD_TITLE = (FONT, 11, "bold")


# ============================================================================
# Splash Screen — plays inro.gif fullscreen as intro animation
# ============================================================================
class SplashScreen(tk.Toplevel):
    """Fullscreen animated GIF intro screen shown on launch."""

    def __init__(self, master, on_done):
        super().__init__(master)
        self.overrideredirect(True)
        self.configure(bg="#000000")

        self._on_done = on_done
        self._frame_idx = 0
        self._frames = []
        self._delays = []
        self._img = None  # keep PIL image alive
        self._screen_w = 1
        self._screen_h = 1

        # Start small so Tk can detect the real screen size
        self.geometry("1x1+0+0")
        self.update_idletasks()

        # Now read true screen size
        self._screen_w = self.winfo_screenwidth()
        self._screen_h = self.winfo_screenheight()

        # Go fullscreen
        self.geometry(f"{self._screen_w}x{self._screen_h}+0+0")
        self.attributes("-topmost", True)
        self.attributes("-fullscreen", True)
        self.configure(bg="#000000")
        self.focus_force()
        self.lift()

        # Canvas (shown immediately as black)
        self._canvas = tk.Canvas(self, width=self._screen_w, height=self._screen_h,
                                  bg="#000000", highlightthickness=0)
        self._canvas.pack(fill="both", expand=True)

        # Loading text while frames decode
        self._loading_label = self._canvas.create_text(
            self._screen_w // 2, self._screen_h // 2,
            text="Loading...", font=(FONT, 14), fill="#58a6ff"
        )

        # Allow skipping at any time
        self.bind("<Button-1>", lambda e: self._finish())
        self.bind("<Escape>", lambda e: self._finish())
        self.bind("<space>", lambda e: self._finish())

        # Force window to render, then start loading frames in background
        self.update()
        self.after(50, self._load_frames)

    def _load_frames(self):
        """Load and resize GIF frames in a background thread, then play."""
        def _do_load():
            from PIL import Image, ImageTk
            gif_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inro.gif")
            img = Image.open(gif_path)
            self._img = img  # prevent GC

            sw, sh = self._screen_w, self._screen_h
            src_w, src_h = img.size
            # Fit entire GIF inside screen (no cropping, black bars if needed)
            scale = min(sw / src_w, sh / src_h)
            new_w = int(src_w * scale)
            new_h = int(src_h * scale)
            offset_x = (sw - new_w) // 2
            offset_y = (sh - new_h) // 2

            frames = []
            delays = []
            try:
                while True:
                    # Use BILINEAR for speed (LANCZOS is too slow per-frame)
                    frame = img.copy().convert("RGBA")
                    frame = frame.resize((new_w, new_h), Image.BILINEAR)
                    # Paste onto black full-screen canvas
                    canvas_img = Image.new("RGBA", (sw, sh), (0, 0, 0, 255))
                    canvas_img.paste(frame, (offset_x, offset_y))
                    frames.append(canvas_img)
                    delay = img.info.get("duration", 30)
                    if delay < 10:
                        delay = 30
                    delays.append(delay)
                    img.seek(img.tell() + 1)
            except EOFError:
                pass

            # Convert to PhotoImage on main thread
            self.after(0, lambda: self._on_frames_loaded(frames, delays))

        threading.Thread(target=_do_load, daemon=True).start()

    def _on_frames_loaded(self, pil_frames, delays):
        """Convert PIL frames to Tk images and start playback."""
        if hasattr(self, "_done"):
            return
        from PIL import ImageTk
        self._delays = delays
        self._frames = [ImageTk.PhotoImage(f) for f in pil_frames]
        pil_frames.clear()  # free PIL memory

        # Remove loading text, create image
        self._canvas.delete(self._loading_label)
        self._image_id = self._canvas.create_image(0, 0, anchor="nw",
                                                      image=self._frames[0])
        self._frame_idx = 0
        self._animate()

    def _animate(self):
        if self._frame_idx >= len(self._frames):
            self._finish()
            return

        self._canvas.itemconfig(self._image_id, image=self._frames[self._frame_idx])
        delay = self._delays[self._frame_idx]
        self._frame_idx += 1
        self.after(delay, self._animate)

    def _finish(self):
        if hasattr(self, "_done"):
            return
        self._done = True
        self.attributes("-fullscreen", False)
        self.destroy()
        self._on_done()


# ============================================================================
# Tool Runner Panel — generic widget for running system tools
# ============================================================================
class ToolRunnerPanel(ttk.Frame):
    """A reusable panel for running a CLI tool with arguments and showing output."""

    def __init__(self, parent, tool_name: str, tool_binary: str,
                 description: str, example_args: str):
        super().__init__(parent)
        self.configure(style="TFrame")
        self._tool_name = tool_name
        self._tool_binary = tool_binary
        self._process: subprocess.Popen | None = None

        # Description
        tk.Label(self, text=f"  {tool_name}", bg="#0d1117", fg="#58a6ff",
                 font=FONT_CARD_TITLE, anchor="w").pack(fill="x", padx=10, pady=(10, 2))
        tk.Label(self, text=description, bg="#0d1117", fg="#8b949e",
                 font=FONT_BODY, anchor="w", wraplength=700).pack(fill="x", padx=14, pady=(0, 6))

        # Check if tool is installed
        self._installed = shutil.which(tool_binary) is not None
        if not self._installed:
            tk.Label(self, text=f"⚠  '{tool_binary}' not found in PATH. Install it to use this feature.",
                     bg="#0d1117", fg="#d29922", font=FONT_BODY, anchor="w").pack(fill="x", padx=14, pady=(0, 6))

        # Input area
        input_frame = tk.Frame(self, bg="#0d1117")
        input_frame.pack(fill="x", padx=14, pady=(0, 4))

        tk.Label(input_frame, text="Args:", bg="#0d1117", fg="#8b949e",
                 font=FONT_BODY).pack(side="left")
        self._args_var = tk.StringVar(value="")
        self._args_entry = tk.Entry(input_frame, textvariable=self._args_var, width=60,
                                     bg="#161b22", fg="#c9d1d9", insertbackground="#c9d1d9",
                                     font=FONT_MONO, relief="flat", bd=2)
        self._args_entry.pack(side="left", padx=(6, 8), fill="x", expand=True)

        self._run_btn = tk.Button(input_frame, text="▶ Run", bg="#238636", fg="white",
                                   font=FONT_BTN_SM, relief="flat", padx=10, cursor="hand2",
                                   command=self._run_tool)
        self._run_btn.pack(side="left")

        self._stop_btn = tk.Button(input_frame, text="■ Stop", bg="#da3633", fg="white",
                                    font=FONT_BTN_SM, relief="flat", padx=10, cursor="hand2",
                                    command=self._stop_tool, state="disabled")
        self._stop_btn.pack(side="left", padx=(4, 0))

        # File picker
        self._file_btn = tk.Button(input_frame, text="📁", bg="#161b22", fg="#8b949e",
                                    font=FONT_BODY, relief="flat", cursor="hand2",
                                    command=self._pick_file)
        self._file_btn.pack(side="left", padx=(4, 0))

        # Example
        tk.Label(self, text=f"Example: {tool_binary} {example_args}",
                 bg="#0d1117", fg="#484f58", font=(FONT, 8), anchor="w").pack(fill="x", padx=14, pady=(0, 6))

        # Output
        self._output = scrolledtext.ScrolledText(
            self, wrap="word", bg="#0d1117", fg="#c9d1d9",
            insertbackground="#c9d1d9", font=FONT_MONO,
            relief="flat", state="disabled", height=16
        )
        self._output.pack(fill="both", expand=True, padx=14, pady=(0, 10))

    def _pick_file(self):
        path = filedialog.askopenfilename(title=f"Select file for {self._tool_name}")
        if path:
            current = self._args_var.get()
            self._args_var.set(f"{current} {path}".strip())

    def _append_output(self, text: str):
        self._output.configure(state="normal")
        self._output.insert("end", text)
        self._output.see("end")
        self._output.configure(state="disabled")

    def _run_tool(self):
        if not self._installed:
            messagebox.showwarning("Tool Not Found",
                                   f"'{self._tool_binary}' is not installed or not in PATH.\n"
                                   f"Install it first (e.g. sudo apt install {self._tool_binary}).")
            return

        args = self._args_var.get().strip()
        if not args:
            messagebox.showinfo("No Arguments", "Please enter arguments for the tool.")
            return

        cmd_list = [self._tool_binary] + args.split()
        self._append_output(f"\n{'='*60}\n$ {self._tool_binary} {args}\n{'='*60}\n")
        self._run_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")

        def run():
            try:
                self._process = subprocess.Popen(
                    cmd_list,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1
                )
                for line in iter(self._process.stdout.readline, ""):
                    self.after(0, self._append_output, line)
                self._process.wait()
                rc = self._process.returncode
                self.after(0, self._append_output, f"\n[Process exited with code {rc}]\n")
            except Exception as e:
                self.after(0, self._append_output, f"\n[Error: {e}]\n")
            finally:
                self._process = None
                self.after(0, lambda: self._run_btn.configure(state="normal"))
                self.after(0, lambda: self._stop_btn.configure(state="disabled"))

        threading.Thread(target=run, daemon=True).start()

    def _stop_tool(self):
        if self._process:
            self._process.terminate()
            self._append_output("\n[Process terminated]\n")


# ============================================================================
# Wordlist Generator Panel
# ============================================================================
class WordlistPanel(ttk.Frame):
    """Quick wordlist generator for use with cracking tools."""

    def __init__(self, parent):
        super().__init__(parent)
        self.configure(style="TFrame")

        tk.Label(self, text="  Wordlist Generator", bg="#0d1117", fg="#58a6ff",
                 font=FONT_CARD_TITLE, anchor="w").pack(fill="x", padx=10, pady=(10, 2))
        tk.Label(self, text="Generate simple wordlists or use built-in sample hashes for practice.",
                 bg="#0d1117", fg="#8b949e", font=FONT_BODY, anchor="w").pack(fill="x", padx=14, pady=(0, 8))

        btn_frame = tk.Frame(self, bg="#0d1117")
        btn_frame.pack(fill="x", padx=14, pady=(0, 8))

        tk.Button(btn_frame, text="Generate Sample Hashes", bg="#1f6feb", fg="white",
                  font=FONT_BTN_SM, relief="flat", padx=10, cursor="hand2",
                  command=self._generate_hashes).pack(side="left")
        tk.Button(btn_frame, text="Generate Mini Wordlist", bg="#1f6feb", fg="white",
                  font=FONT_BTN_SM, relief="flat", padx=10, cursor="hand2",
                  command=self._generate_wordlist).pack(side="left", padx=(8, 0))

        self._output = scrolledtext.ScrolledText(
            self, wrap="word", bg="#0d1117", fg="#c9d1d9",
            insertbackground="#c9d1d9", font=FONT_MONO,
            relief="flat", state="disabled", height=16
        )
        self._output.pack(fill="both", expand=True, padx=14, pady=(0, 10))

    def _append(self, text: str):
        self._output.configure(state="normal")
        self._output.insert("end", text)
        self._output.see("end")
        self._output.configure(state="disabled")

    def _generate_hashes(self):
        import hashlib
        self._output.configure(state="normal")
        self._output.delete("1.0", "end")
        self._output.configure(state="disabled")

        passwords = [
            "password", "123456", "admin", "letmein", "welcome",
            "monkey", "dragon", "master", "qwerty", "login",
            "abc123", "starwars", "trustno1", "iloveyou", "shadow",
        ]
        base = os.path.dirname(os.path.abspath(__file__))
        hash_file = os.path.join(base, "sample_hashes.txt")
        lines = []
        self._append("Generating MD5 hashes for common passwords...\n\n")
        for pw in passwords:
            h = hashlib.md5(pw.encode()).hexdigest()
            lines.append(h)
            self._append(f"  {h}  ←  ???\n")

        with open(hash_file, "w") as f:
            f.write("\n".join(lines) + "\n")
        self._append(f"\nSaved to: {hash_file}\n")
        self._append(f"Use with: john --format=raw-md5 {hash_file}\n")
        self._append(f"  or:     hashcat -m 0 {hash_file} wordlist.txt\n")

    def _generate_wordlist(self):
        self._output.configure(state="normal")
        self._output.delete("1.0", "end")
        self._output.configure(state="disabled")

        words = [
            "password", "123456", "12345678", "qwerty", "abc123",
            "monkey", "1234567", "letmein", "trustno1", "dragon",
            "baseball", "iloveyou", "master", "sunshine", "ashley",
            "bailey", "shadow", "123123", "654321", "superman",
            "qazwsx", "michael", "football", "password1", "password123",
            "batman", "login", "starwars", "admin", "welcome",
            "hello", "charlie", "donald", "love", "jesus",
        ]
        base = os.path.dirname(os.path.abspath(__file__))
        wl_file = os.path.join(base, "wordlist.txt")
        with open(wl_file, "w") as f:
            f.write("\n".join(words) + "\n")
        self._append(f"Generated wordlist with {len(words)} entries.\n")
        self._append(f"Saved to: {wl_file}\n\n")
        for w in words:
            self._append(f"  {w}\n")


# ============================================================================
# Nmap Panel
# ============================================================================
class NmapPanel(ttk.Frame):
    """Quick-launch panel for common nmap scans against localhost."""

    def __init__(self, parent, port_var: tk.StringVar):
        super().__init__(parent)
        self.configure(style="TFrame")
        self._port_var = port_var
        self._process: subprocess.Popen | None = None

        tk.Label(self, text="  Nmap Scanner", bg="#0d1117", fg="#58a6ff",
                 font=FONT_CARD_TITLE, anchor="w").pack(fill="x", padx=10, pady=(10, 2))
        tk.Label(self, text="Run nmap against localhost to scan the lab server.",
                 bg="#0d1117", fg="#8b949e", font=FONT_BODY, anchor="w").pack(fill="x", padx=14, pady=(0, 6))

        installed = shutil.which("nmap") is not None
        if not installed:
            tk.Label(self, text="⚠  'nmap' not found in PATH. Install: sudo apt install nmap",
                     bg="#0d1117", fg="#d29922", font=FONT_BODY, anchor="w").pack(fill="x", padx=14, pady=(0, 6))

        btn_frame = tk.Frame(self, bg="#0d1117")
        btn_frame.pack(fill="x", padx=14, pady=(0, 4))

        scans = [
            ("Quick Scan", "-sV -T4 127.0.0.1 -p {port}"),
            ("Service Detection", "-sV -sC 127.0.0.1 -p {port}"),
            ("Full Port Scan", "-p- 127.0.0.1"),
        ]
        for label, args_tmpl in scans:
            tk.Button(btn_frame, text=label, bg="#1f6feb", fg="white",
                      font=FONT_BTN_SM, relief="flat", padx=8, cursor="hand2",
                      command=lambda t=args_tmpl: self._run_scan(t)).pack(side="left", padx=(0, 6))

        self._stop_btn = tk.Button(btn_frame, text="■ Stop", bg="#da3633", fg="white",
                                    font=FONT_BTN_SM, relief="flat", padx=8, cursor="hand2",
                                    command=self._stop_scan, state="disabled")
        self._stop_btn.pack(side="left")

        # Custom args
        custom_frame = tk.Frame(self, bg="#0d1117")
        custom_frame.pack(fill="x", padx=14, pady=(4, 6))
        tk.Label(custom_frame, text="Custom:", bg="#0d1117", fg="#8b949e",
                 font=FONT_BODY).pack(side="left")
        self._custom_var = tk.StringVar()
        tk.Entry(custom_frame, textvariable=self._custom_var, width=50,
                 bg="#161b22", fg="#c9d1d9", insertbackground="#c9d1d9",
                 font=FONT_MONO, relief="flat", bd=2).pack(side="left", padx=(6, 8), fill="x", expand=True)
        tk.Button(custom_frame, text="▶ Run", bg="#238636", fg="white",
                  font=FONT_BTN_SM, relief="flat", padx=8, cursor="hand2",
                  command=lambda: self._run_scan(self._custom_var.get())).pack(side="left")

        self._output = scrolledtext.ScrolledText(
            self, wrap="word", bg="#0d1117", fg="#c9d1d9",
            insertbackground="#c9d1d9", font=FONT_MONO,
            relief="flat", state="disabled", height=16
        )
        self._output.pack(fill="both", expand=True, padx=14, pady=(0, 10))

    def _append(self, text: str):
        self._output.configure(state="normal")
        self._output.insert("end", text)
        self._output.see("end")
        self._output.configure(state="disabled")

    def _run_scan(self, args_template: str):
        if not shutil.which("nmap"):
            messagebox.showwarning("Nmap Not Found", "Install nmap first: sudo apt install nmap")
            return
        port = self._port_var.get()
        args = args_template.format(port=port)
        cmd_list = ["nmap"] + args.split()
        self._append(f"\n{'='*60}\n$ nmap {args}\n{'='*60}\n")
        self._stop_btn.configure(state="normal")

        def run():
            try:
                self._process = subprocess.Popen(
                    cmd_list,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1
                )
                for line in iter(self._process.stdout.readline, ""):
                    self.after(0, self._append, line)
                self._process.wait()
                rc = self._process.returncode
                self.after(0, self._append, f"\n[Exited with code {rc}]\n")
            except Exception as e:
                self.after(0, self._append, f"\n[Error: {e}]\n")
            finally:
                self._process = None
                self.after(0, lambda: self._stop_btn.configure(state="disabled"))

        threading.Thread(target=run, daemon=True).start()

    def _stop_scan(self):
        if self._process:
            self._process.terminate()
            self._append("\n[Scan terminated]\n")


# ============================================================================
# Main Application
# ============================================================================
class SnakeSysApp(tk.Tk):

    def __init__(self):
        super().__init__()
        self.withdraw()  # Hide main window during splash
        self.title("SnakeSys — Pentest Practice Lab")
        self.geometry("920x700")
        self.configure(bg="#0d1117")
        self.resizable(True, True)

        self._server_thread: threading.Thread | None = None
        self._server_running = False
        self._flask_app = None
        self._server_obj = None
        self._port = 5000
        self._is_fullscreen = False

        # Show splash then build UI
        self._splash = SplashScreen(self, self._after_splash)

    def _after_splash(self):
        # Use the screen size the splash already detected
        screen_w = self._splash._screen_w
        screen_h = self._splash._screen_h
        self.geometry(f"{screen_w}x{screen_h}+0+0")
        self._is_fullscreen = True

        # Set window / taskbar icon
        icon_path = os.path.join(os.path.dirname(__file__), "ascii-art.png")
        if os.path.exists(icon_path):
            from PIL import Image as _PILImage, ImageTk as _PILImageTk
            _ico = _PILImageTk.PhotoImage(_PILImage.open(icon_path))
            self.iconphoto(True, _ico)
            self._icon_ref = _ico  # prevent GC

        self._build_ui()
        self.attributes("-fullscreen", True)
        self.deiconify()  # Show main window
        self.bind("<F11>", self._toggle_fullscreen)

    def _toggle_fullscreen(self, event=None):
        self._is_fullscreen = not self._is_fullscreen
        self.attributes("-fullscreen", self._is_fullscreen)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Header.TLabel", background="#0d1117", foreground="#58a6ff",
                         font=FONT_HEAD)
        style.configure("Sub.TLabel", background="#0d1117", foreground="#8b949e",
                         font=FONT_SUB)
        style.configure("Status.TLabel", background="#0d1117", foreground="#f85149",
                         font=(FONT, 10, "bold"))
        style.configure("TFrame", background="#0d1117")
        style.configure("TNotebook", background="#0d1117")
        style.configure("TNotebook.Tab", background="#161b22", foreground="#8b949e",
                         font=FONT_BODY, padding=[12, 4])
        style.map("TNotebook.Tab",
                  background=[("selected", "#0d1117")],
                  foreground=[("selected", "#58a6ff")])

        # Header
        header_frame = ttk.Frame(self)
        header_frame.pack(fill="x", padx=20, pady=(15, 0))
        ttk.Label(header_frame, text="🐍 SnakeSys", style="Header.TLabel").pack(side="left")
        self._status_label = ttk.Label(header_frame, text="● Server Stopped", style="Status.TLabel")
        self._status_label.pack(side="right")

        ttk.Label(self, text="Local Penetration Testing Practice Lab — fully isolated on localhost",
                  style="Sub.TLabel").pack(anchor="w", padx=20, pady=(2, 10))

        # Controls
        ctrl_frame = ttk.Frame(self)
        ctrl_frame.pack(fill="x", padx=20, pady=(0, 10))

        self._start_btn = tk.Button(ctrl_frame, text="▶  Start Lab Server", bg="#238636", fg="white",
                                     activebackground="#2ea043", font=FONT_BTN,
                                     relief="flat", padx=12, pady=4, cursor="hand2",
                                     command=self._start_server)
        self._start_btn.pack(side="left")

        self._stop_btn = tk.Button(ctrl_frame, text="■  Stop Server", bg="#da3633", fg="white",
                                    activebackground="#f85149", font=FONT_BTN,
                                    relief="flat", padx=12, pady=4, cursor="hand2",
                                    command=self._stop_server, state="disabled")
        self._stop_btn.pack(side="left", padx=(8, 0))

        self._open_btn = tk.Button(ctrl_frame, text="🌐 Open in Browser", bg="#1f6feb", fg="white",
                                    activebackground="#388bfd", font=FONT_SUB,
                                    relief="flat", padx=12, pady=4, cursor="hand2",
                                    command=self._open_browser, state="disabled")
        self._open_btn.pack(side="left", padx=(8, 0))

        # Port selector
        tk.Label(ctrl_frame, text="Port:", bg="#0d1117", fg="#8b949e",
                 font=FONT_SUB).pack(side="left", padx=(20, 4))
        self._port_var = tk.StringVar(value="5000")
        port_entry = tk.Entry(ctrl_frame, textvariable=self._port_var, width=6,
                              bg="#161b22", fg="#c9d1d9", insertbackground="#c9d1d9",
                              font=FONT_SUB, relief="flat", bd=2)
        port_entry.pack(side="left")

        # Notebook (tabs)
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=20, pady=(0, 15))

        # Tab: Challenges
        challenges_frame = ttk.Frame(nb)
        nb.add(challenges_frame, text="  Challenges  ")
        self._build_challenges(challenges_frame)

        # Tab: Nmap
        nmap_frame = NmapPanel(nb, self._port_var)
        nb.add(nmap_frame, text="  Nmap  ")

        # Tab: John the Ripper
        john_panel = ToolRunnerPanel(
            nb, tool_name="John the Ripper", tool_binary="john",
            description="Crack password hashes. Generate sample hashes from the Wordlists tab first.",
            example_args="--format=raw-md5 sample_hashes.txt",
        )
        nb.add(john_panel, text="  John  ")

        # Tab: Hashcat
        hashcat_panel = ToolRunnerPanel(
            nb, tool_name="Hashcat", tool_binary="hashcat",
            description="Advanced password recovery. Use -m 0 for MD5, -a 0 for dictionary attack.",
            example_args="-m 0 -a 0 sample_hashes.txt wordlist.txt",
        )
        nb.add(hashcat_panel, text="  Hashcat  ")

        # Tab: Hydra
        hydra_panel = ToolRunnerPanel(
            nb, tool_name="Hydra", tool_binary="hydra",
            description="Network login cracker. Try brute-forcing the lab's login page.",
            example_args='-l admin -P wordlist.txt 127.0.0.1 http-post-form "/login:username=^USER^&password=^PASS^:Invalid"',
        )
        nb.add(hydra_panel, text="  Hydra  ")

        # Tab: SQLMap
        sqlmap_panel = ToolRunnerPanel(
            nb, tool_name="SQLMap", tool_binary="sqlmap",
            description="Automatic SQL injection tool. Point it at the lab's search endpoint.",
            example_args='-u "http://127.0.0.1:5000/search?q=test" --batch --dbs',
        )
        nb.add(sqlmap_panel, text="  SQLMap  ")

        # Tab: Gobuster
        gobuster_panel = ToolRunnerPanel(
            nb, tool_name="Gobuster", tool_binary="gobuster",
            description="Directory/file brute-forcer. Discover hidden endpoints on the lab server.",
            example_args="dir -u http://127.0.0.1:5000 -w /usr/share/wordlists/dirb/common.txt",
        )
        nb.add(gobuster_panel, text="  Gobuster  ")

        # Tab: Nikto
        nikto_panel = ToolRunnerPanel(
            nb, tool_name="Nikto", tool_binary="nikto",
            description="Web server scanner. Scan the lab server for vulnerabilities.",
            example_args="-h http://127.0.0.1:5000",
        )
        nb.add(nikto_panel, text="  Nikto  ")

        # Tab: Wordlists
        wl_panel = WordlistPanel(nb)
        nb.add(wl_panel, text="  Wordlists  ")

        # Tab: Server Log
        log_frame = ttk.Frame(nb)
        nb.add(log_frame, text="  Server Log  ")
        self._log_text = scrolledtext.ScrolledText(
            log_frame, wrap="word", bg="#0d1117", fg="#c9d1d9",
            insertbackground="#c9d1d9", font=FONT_MONO,
            relief="flat", state="disabled"
        )
        self._log_text.pack(fill="both", expand=True, padx=5, pady=5)

        # Tab: About
        about_frame = ttk.Frame(nb)
        nb.add(about_frame, text="  About  ")
        about_text = (
            "SnakeSys — Pentest Practice Lab\n\n"
            "A completely local, self-contained environment for\n"
            "practicing web vulnerability exploitation and using\n"
            "common pentesting tools.\n\n"
            "All vulnerabilities are intentional and sandboxed.\n"
            "No real system commands are executed by challenges.\n"
            "Nothing is exposed outside localhost.\n\n"
            "Web Challenges:\n"
            "  • SQL Injection (Login Bypass & Data Extraction)\n"
            "  • Reflected XSS\n"
            "  • Directory Traversal\n"
            "  • Command Injection (Simulated)\n"
            "  • IDOR\n\n"
            "Integrated Tools:\n"
            "  • Nmap, John the Ripper, Hashcat\n"
            "  • Hydra, SQLMap, Gobuster, Nikto\n"
            "  • Wordlist & hash generator\n\n"
            "Find flags in FLAG{...} format and submit them\n"
            "on the web dashboard."
        )
        tk.Label(about_frame, text=about_text, bg="#0d1117", fg="#c9d1d9",
                 font=FONT_MONO, justify="left", anchor="nw").pack(
            fill="both", expand=True, padx=15, pady=15
        )

    def _build_challenges(self, parent):
        canvas = tk.Canvas(parent, bg="#0d1117", highlightthickness=0)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)

        scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        challenges = [
            ("SQL Injection — Login Bypass", "/login",
             "Use SQL injection to bypass authentication and gain admin access.",
             "Difficulty: Easy", "web"),
            ("SQL Injection — Product Search", "/search",
             "Extract hidden data (secret_note column) via the search feature.",
             "Difficulty: Medium", "web"),
            ("Reflected XSS", "/greet?name=World",
             "Inject a <script> tag through the name parameter.",
             "Difficulty: Easy", "web"),
            ("Directory Traversal", "/files",
             "Read restricted files like secret/flag.txt by manipulating the path.",
             "Difficulty: Easy", "web"),
            ("Command Injection", "/ping",
             "Chain commands using ; or && in the ping tool (simulated, safe).",
             "Difficulty: Easy", "web"),
            ("IDOR — Profile Access", "/profile/3",
             "Access the admin profile by changing the user ID in the URL.",
             "Difficulty: Easy", "web"),
        ]

        # --- Section header: Tool Challenges ---
        sep1 = tk.Frame(scroll_frame, bg="#0d1117")
        sep1.pack(fill="x", padx=10, pady=(15, 5))
        tk.Label(sep1, text="──── 🔧 Tool Challenges ────", bg="#0d1117", fg="#58a6ff",
                 font=FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(sep1, text="Generate hashes/wordlists from the Wordlists tab first, then use the tool tabs.",
                 bg="#0d1117", fg="#484f58", font=FONT_BODY).pack(anchor="w")

        tool_challenges = [
            ("Hashcat — MD5 Dictionary Attack",
             "Go to Wordlists tab → generate hashes & wordlist. Then in the Hashcat tab run:\n"
             "  -m 0 -a 0 sample_hashes.txt wordlist.txt\n"
             "Crack all 15 MD5 hashes to reveal the original passwords.",
             "Difficulty: Easy", "hashcat"),
            ("Hashcat — Brute Force Attack",
             "Try brute-forcing short passwords with mask attack:\n"
             "  -m 0 -a 3 sample_hashes.txt ?l?l?l?l?l?l\n"
             "This tries all 6-char lowercase combos. Can you crack 'admin'?",
             "Difficulty: Medium", "hashcat"),
            ("John the Ripper — Crack MD5 Hashes",
             "Go to Wordlists tab → generate hashes. Then in the John tab run:\n"
             "  --format=raw-md5 --wordlist=wordlist.txt sample_hashes.txt\n"
             "See how many passwords John can recover.",
             "Difficulty: Easy", "john"),
            ("John the Ripper — Show Cracked",
             "After cracking, view results with:\n"
             "  --format=raw-md5 --show sample_hashes.txt\n"
             "Compare the number cracked vs total hashes.",
             "Difficulty: Easy", "john"),
            ("Hydra — Brute Force Web Login",
             "Start the lab server, then in the Hydra tab run:\n"
             '  -l admin -P wordlist.txt 127.0.0.1 http-post-form "/login:username=^USER^&password=^PASS^:Invalid"\n'
             "Find the admin password by brute-forcing the login form.",
             "Difficulty: Medium", "hydra"),
            ("SQLMap — Automated SQL Injection",
             "Start the lab server, then in the SQLMap tab run:\n"
             '  -u "http://127.0.0.1:5000/search?q=test" --batch --dump\n'
             "Let SQLMap automatically find and exploit the SQL injection.",
             "Difficulty: Easy", "sqlmap"),
            ("Nmap — Service Fingerprinting",
             "Start the lab server, then use the Nmap tab's Quick Scan button.\n"
             "Identify the web server version and open ports on localhost.",
             "Difficulty: Easy", "nmap"),
            ("Gobuster — Directory Discovery",
             "Start the lab server, then in the Gobuster tab run:\n"
             "  dir -u http://127.0.0.1:5000 -w wordlist.txt\n"
             "Discover hidden endpoints. (Use a real wordlist for better results.)",
             "Difficulty: Easy", "gobuster"),
            ("Nikto — Vulnerability Scan",
             "Start the lab server, then in the Nikto tab run:\n"
             "  -h http://127.0.0.1:5000\n"
             "See what vulnerabilities Nikto detects in the lab.",
             "Difficulty: Easy", "nikto"),
        ]

        TOOL_COLORS = {
            "hashcat": "#f97583", "john": "#f97583", "hydra": "#d2a8ff",
            "sqlmap": "#79c0ff", "nmap": "#56d364", "gobuster": "#56d364",
            "nikto": "#56d364",
        }

        for title, desc, diff, tool in tool_challenges:
            card = tk.Frame(scroll_frame, bg="#161b22", highlightbackground="#30363d",
                           highlightthickness=1, padx=12, pady=10)
            card.pack(fill="x", padx=10, pady=5)

            top = tk.Frame(card, bg="#161b22")
            top.pack(fill="x")

            badge_color = TOOL_COLORS.get(tool, "#58a6ff")
            tk.Label(top, text=f" {tool} ", bg="#161b22", fg=badge_color,
                     font=(FONT, 8)).pack(side="left", padx=(0, 8))
            tk.Label(top, text=title, bg="#161b22", fg="#f0f6fc",
                     font=FONT_CARD_TITLE).pack(side="left")
            tk.Label(top, text=diff, bg="#161b22", fg="#8b949e",
                     font=FONT_BODY).pack(side="right")

            tk.Label(card, text=desc, bg="#161b22", fg="#8b949e",
                     font=FONT_BODY, anchor="w", justify="left").pack(fill="x", pady=(4, 2))

        # --- Section header: Web Challenges ---
        sep0 = tk.Frame(scroll_frame, bg="#0d1117")
        sep0.pack(fill="x", padx=10, pady=(5, 5))
        tk.Label(sep0, text="──── 🌐 Web Challenges ────", bg="#0d1117", fg="#58a6ff",
                 font=FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(sep0, text="Start the lab server first, then open challenges in your browser.",
                 bg="#0d1117", fg="#484f58", font=FONT_BODY).pack(anchor="w")

        for i, (title, path, desc, diff, _cat) in enumerate(challenges):
            card = tk.Frame(scroll_frame, bg="#161b22", highlightbackground="#30363d",
                           highlightthickness=1, padx=12, pady=10)
            card.pack(fill="x", padx=10, pady=5)

            top = tk.Frame(card, bg="#161b22")
            top.pack(fill="x")
            tk.Label(top, text=title, bg="#161b22", fg="#f0f6fc",
                     font=FONT_CARD_TITLE).pack(side="left")
            tk.Label(top, text=diff, bg="#161b22", fg="#8b949e",
                     font=FONT_BODY).pack(side="right")

            tk.Label(card, text=desc, bg="#161b22", fg="#8b949e",
                     font=FONT_BODY, anchor="w").pack(fill="x", pady=(4, 6))

            link_btn = tk.Button(
                card, text=f"Open → http://localhost:{self._port}{path}",
                bg="#161b22", fg="#58a6ff", font=FONT_BODY,
                relief="flat", cursor="hand2", activeforeground="#58a6ff",
                activebackground="#1f3a5f",
                command=lambda p=path: self._open_browser(p)
            )
            link_btn.pack(anchor="w")

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    # ------------------------------------------------------------------
    # Server management
    # ------------------------------------------------------------------
    def _log(self, msg: str):
        self._log_text.configure(state="normal")
        self._log_text.insert("end", msg + "\n")
        self._log_text.see("end")
        self._log_text.configure(state="disabled")

    def _start_server(self):
        try:
            self._port = int(self._port_var.get())
        except ValueError:
            messagebox.showerror("Invalid Port", "Please enter a valid port number.")
            return

        if self._server_running:
            return

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", self._port)) == 0:
                messagebox.showerror("Port In Use", f"Port {self._port} is already in use.")
                return

        self._log(f"[*] Starting SnakeSys lab server on http://127.0.0.1:{self._port} ...")

        from vuln_server import create_app
        self._flask_app = create_app()

        def run_server():
            from werkzeug.serving import make_server
            self._server_obj = make_server("127.0.0.1", self._port, self._flask_app)
            self._server_running = True
            self.after(0, self._on_server_started)
            self._server_obj.serve_forever()

        self._server_thread = threading.Thread(target=run_server, daemon=True)
        self._server_thread.start()
        self.after(500, self._check_server_started)

    def _check_server_started(self):
        if self._server_running:
            self._on_server_started()
        else:
            self.after(300, self._check_server_started)

    def _on_server_started(self):
        self._log(f"[+] Server is running at http://127.0.0.1:{self._port}")
        self._log("[+] Open the URL in your browser or use your pentesting tools.")
        self._log(f"[+] 6 challenges loaded with hidden flags.\n")
        self._status_label.configure(text="● Server Running", foreground="#3fb950")
        self._start_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        self._open_btn.configure(state="normal")

    def _stop_server(self):
        if self._server_obj:
            self._log("[*] Shutting down server...")
            self._server_obj.shutdown()
            self._server_running = False
            self._server_obj = None
            self._log("[-] Server stopped.\n")
            self._status_label.configure(text="● Server Stopped", foreground="#f85149")
            self._start_btn.configure(state="normal")
            self._stop_btn.configure(state="disabled")
            self._open_btn.configure(state="disabled")

    def _open_browser(self, path="/"):
        if self._server_running:
            webbrowser.open(f"http://127.0.0.1:{self._port}{path}")
        else:
            messagebox.showinfo("Server Not Running", "Start the server first.")

    def destroy(self):
        if self._server_obj:
            self._server_obj.shutdown()
        super().destroy()


if __name__ == "__main__":
    app = SnakeSysApp()
    app.mainloop()
