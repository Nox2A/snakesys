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

# PyInstaller bundle support
if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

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

        # Force window to render, then start loading frames in background
        self.update()
        self.focus_force()
        self.after(50, self._load_frames)

    def _load_frames(self):
        """Load and resize GIF frames in a background thread, then play."""
        def _do_load():
            from PIL import Image, ImageTk
            gif_path = os.path.join(BASE_DIR, "inro.gif")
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
        base = os.path.dirname(os.path.abspath(sys.argv[0])) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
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
        base = os.path.dirname(os.path.abspath(sys.argv[0])) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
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
        icon_path = os.path.join(BASE_DIR, "ascii-art.png")
        if os.path.exists(icon_path):
            from PIL import Image as _PILImage, ImageTk as _PILImageTk
            _ico = _PILImageTk.PhotoImage(_PILImage.open(icon_path))
            self.iconphoto(True, _ico)
            self._icon_ref = _ico  # prevent GC

        self._build_ui()
        self.attributes("-fullscreen", True)
        self.deiconify()  # Show main window
        self.bind("<F11>", self._toggle_fullscreen)
        self.bind("<Alt-F4>", lambda e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)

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

        # Tab: Installs
        installs_frame = ttk.Frame(nb)
        nb.add(installs_frame, text="  Installs  ")
        self._build_installs(installs_frame)

        # Tab: About
        about_frame = ttk.Frame(nb)
        nb.add(about_frame, text="  About  ")
        self._build_about(about_frame)

    def _build_installs(self, parent):
        canvas = tk.Canvas(parent, bg="#0d1117", highlightthickness=0)
        sb = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg="#0d1117")
        cw = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _fc(e):
            canvas.configure(scrollregion=canvas.bbox("all"))
        def _cc(e):
            canvas.itemconfigure(cw, width=e.width)
        inner.bind("<Configure>", _fc)
        canvas.bind("<Configure>", _cc)
        canvas.configure(yscrollcommand=sb.set)

        def _scroll(e):
            canvas.yview_scroll(-1 if e.num == 4 else 1, "units")
        def _bind_scroll(e):
            canvas.bind_all("<Button-4>", _scroll)
            canvas.bind_all("<Button-5>", _scroll)
        def _unbind_scroll(e):
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")
        canvas.bind("<Enter>", _bind_scroll)
        canvas.bind("<Leave>", _unbind_scroll)

        # Header
        tk.Label(inner, text="📦 Tool Installation Guide", bg="#0d1117", fg="#58a6ff",
                 font=(FONT, 18, "bold")).pack(anchor="w", padx=20, pady=(20, 4))
        tk.Label(inner, text="Commands to install each tool on Linux and Windows.",
                 bg="#0d1117", fg="#8b949e", font=(FONT, 11)).pack(anchor="w", padx=20, pady=(0, 16))

        tools = [
            ("Nmap", "#56d364",
             "Network scanner — port scanning, service detection, OS fingerprinting.",
             [("Debian / Ubuntu / Kali", "sudo apt install nmap"),
              ("Fedora / RHEL", "sudo dnf install nmap"),
              ("Arch Linux", "sudo pacman -S nmap"),
              ("macOS (Homebrew)", "brew install nmap"),
              ("Windows", "Download installer from https://nmap.org/download.html\n"
               "Or with Chocolatey:  choco install nmap"),
              ("Verify", "nmap --version")]),

            ("John the Ripper", "#f97583",
             "Password cracker — supports 300+ hash formats, wordlist & brute-force modes.",
             [("Debian / Ubuntu / Kali", "sudo apt install john"),
              ("Fedora / RHEL", "sudo dnf install john"),
              ("Arch Linux", "sudo pacman -S john"),
              ("macOS (Homebrew)", "brew install john"),
              ("Windows", "Download jumbo build from https://www.openwall.com/john/\n"
               "Or with Chocolatey:  choco install john"),
              ("Verify", "john --help")]),

            ("Hashcat", "#f97583",
             "GPU-accelerated password cracker — the fastest hash recovery tool.",
             [("Debian / Ubuntu / Kali", "sudo apt install hashcat"),
              ("Fedora / RHEL", "sudo dnf install hashcat"),
              ("Arch Linux", "sudo pacman -S hashcat"),
              ("macOS (Homebrew)", "brew install hashcat"),
              ("Windows", "Download from https://hashcat.net/hashcat/\n"
               "Extract the ZIP and run hashcat.exe from the folder.\n"
               "Requires GPU drivers (NVIDIA CUDA / AMD OpenCL)."),
              ("Verify", "hashcat --version")]),

            ("Hydra", "#d2a8ff",
             "Network login cracker — brute-forces HTTP, SSH, FTP, MySQL and more.",
             [("Debian / Ubuntu / Kali", "sudo apt install hydra"),
              ("Fedora / RHEL", "sudo dnf install hydra"),
              ("Arch Linux", "sudo pacman -S hydra"),
              ("macOS (Homebrew)", "brew install hydra"),
              ("Windows", "Use WSL (Windows Subsystem for Linux) and install via apt:\n"
               "  wsl --install\n"
               "  sudo apt install hydra\n"
               "Native Windows builds are not officially supported."),
              ("Verify", "hydra -h")]),

            ("SQLMap", "#79c0ff",
             "Automated SQL injection tool — detects, exploits, and dumps databases.",
             [("Debian / Ubuntu / Kali", "sudo apt install sqlmap"),
              ("Fedora / RHEL", "sudo dnf install sqlmap"),
              ("Arch Linux", "sudo pacman -S sqlmap"),
              ("macOS (Homebrew)", "brew install sqlmap"),
              ("Any OS (pip)", "pip install sqlmap"),
              ("Any OS (git)", "git clone https://github.com/sqlmapproject/sqlmap.git\n"
               "cd sqlmap && python sqlmap.py --version"),
              ("Windows", "pip install sqlmap\n"
               "Or download from https://sqlmap.org/ and run with Python."),
              ("Verify", "sqlmap --version")]),

            ("Gobuster", "#56d364",
             "Directory/file brute-forcer — discovers hidden web paths and subdomains.",
             [("Debian / Ubuntu / Kali", "sudo apt install gobuster"),
              ("Fedora / RHEL", "sudo dnf install gobuster"),
              ("Arch Linux", "yay -S gobuster  (AUR)"),
              ("macOS (Homebrew)", "brew install gobuster"),
              ("Any OS (Go)", "go install github.com/OJ/gobuster/v3@latest"),
              ("Windows", "Download binary from https://github.com/OJ/gobuster/releases\n"
               "Or install Go and run:  go install github.com/OJ/gobuster/v3@latest"),
              ("Verify", "gobuster --help")]),

            ("Nikto", "#56d364",
             "Web server vulnerability scanner — checks for 6700+ dangerous files & configs.",
             [("Debian / Ubuntu / Kali", "sudo apt install nikto"),
              ("Fedora / RHEL", "sudo dnf install nikto"),
              ("Arch Linux", "sudo pacman -S nikto"),
              ("macOS (Homebrew)", "brew install nikto"),
              ("Any OS (git)", "git clone https://github.com/sullo/nikto.git\n"
               "cd nikto/program && perl nikto.pl -h"),
              ("Windows", "Install Perl (e.g. Strawberry Perl) then clone the repo:\n"
               "  git clone https://github.com/sullo/nikto.git\n"
               "  cd nikto\\program && perl nikto.pl -h"),
              ("Verify", "nikto -Version")]),

            ("Wordlists (SecLists / rockyou.txt)", "#d29922",
             "Collections of passwords, usernames, directories for brute-forcing.",
             [("Kali Linux", "Pre-installed at /usr/share/wordlists/\n"
               "gunzip /usr/share/wordlists/rockyou.txt.gz"),
              ("Debian / Ubuntu", "sudo apt install seclists\n"
               "Installed to /usr/share/seclists/"),
              ("Any OS (git)", "git clone https://github.com/danielmiessler/SecLists.git"),
              ("Windows", "git clone https://github.com/danielmiessler/SecLists.git\n"
               "Or download ZIP from https://github.com/danielmiessler/SecLists/archive/master.zip"),
              ("Quick Install (all)", "# SnakeSys can also generate basic wordlists & hashes\n"
               "# from the Wordlists tab — no download needed for practice!")]),
        ]

        for tool_name, color, description, commands in tools:
            card = tk.Frame(inner, bg="#161b22", highlightbackground="#30363d",
                          highlightthickness=1, padx=14, pady=12)
            card.pack(fill="x", padx=20, pady=6)

            # Tool header
            hdr = tk.Frame(card, bg="#161b22")
            hdr.pack(fill="x", pady=(0, 6))
            tk.Label(hdr, text=tool_name, bg="#161b22", fg=color,
                     font=(FONT, 14, "bold")).pack(side="left")

            tk.Label(card, text=description, bg="#161b22", fg="#8b949e",
                     font=FONT_BODY, wraplength=700, justify="left", anchor="w").pack(
                anchor="w", fill="x", pady=(0, 8))

            for platform, cmd in commands:
                row = tk.Frame(card, bg="#161b22")
                row.pack(fill="x", pady=2)
                tk.Label(row, text=f"  {platform}:", bg="#161b22", fg="#58a6ff",
                         font=(FONT, 9, "bold"), anchor="w", width=28).pack(side="left", anchor="n")
                tk.Label(row, text=cmd, bg="#0d1117", fg="#c9d1d9",
                         font=(FONT, 9), anchor="w", justify="left",
                         padx=8, pady=3, relief="flat").pack(side="left", fill="x", expand=True)

        # Tip at bottom
        tip = tk.Frame(inner, bg="#161b22", highlightbackground="#d29922",
                      highlightthickness=1, padx=14, pady=12)
        tip.pack(fill="x", padx=20, pady=(12, 20))
        tk.Label(tip, text="💡 Tip: On Kali Linux", bg="#161b22", fg="#d29922",
                 font=(FONT, 12, "bold")).pack(anchor="w")
        tk.Label(tip, text=(
            "Most of these tools come pre-installed on Kali Linux. If you're serious about pentesting, "
            "consider running Kali as a VM (VirtualBox/VMware) or via WSL2 on Windows. "
            "All tools above are tested and available out of the box."
        ), bg="#161b22", fg="#c9d1d9", font=FONT_BODY, wraplength=700,
            justify="left").pack(anchor="w", pady=(4, 0))

        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _build_about(self, parent):
        canvas = tk.Canvas(parent, bg="#0d1117", highlightthickness=0)
        sb = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg="#0d1117")
        cw = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _fc(e):
            canvas.configure(scrollregion=canvas.bbox("all"))
        def _cc(e):
            canvas.itemconfigure(cw, width=e.width)
        inner.bind("<Configure>", _fc)
        canvas.bind("<Configure>", _cc)
        canvas.configure(yscrollcommand=sb.set)

        def _scroll(e):
            canvas.yview_scroll(-1 if e.num == 4 else 1, "units")
        def _bind_scroll(e):
            canvas.bind_all("<Button-4>", _scroll)
            canvas.bind_all("<Button-5>", _scroll)
        def _unbind_scroll(e):
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")
        canvas.bind("<Enter>", _bind_scroll)
        canvas.bind("<Leave>", _unbind_scroll)

        # --- Header ---
        tk.Label(inner, text="🐍 SnakeSys", bg="#0d1117", fg="#58a6ff",
                 font=(FONT, 22, "bold")).pack(anchor="w", padx=20, pady=(20, 4))
        tk.Label(inner, text="Pentest Practice Lab", bg="#0d1117", fg="#8b949e",
                 font=(FONT, 13)).pack(anchor="w", padx=20, pady=(0, 12))

        tk.Label(inner, text=(
            "A completely local, self-contained environment for practicing "
            "web vulnerability exploitation and using common pentesting tools.\n"
            "All vulnerabilities are intentional and sandboxed. Nothing is exposed outside localhost."
        ), bg="#0d1117", fg="#c9d1d9", font=FONT_BODY, wraplength=750,
            justify="left").pack(anchor="w", padx=20, pady=(0, 16))

        # --- Concept glossary ---
        concepts = [
            ("🔐 What is a Hash?",
             "A hash is a one-way mathematical function that converts data (like a password) into a "
             "fixed-length string of characters. For example, the MD5 hash of 'password123' is always "
             "482c811da5d5b4bc6d497ffa98491e38. Hashing is one-way — you can't reverse it to get the "
             "original password. Instead, attackers try hashing millions of guesses and comparing them "
             "to the target hash. This is called hash cracking.\n\n"
             "Common hash types:\n"
             "  • MD5 — Fast, widely used, considered weak (32 hex chars)\n"
             "  • SHA-1 — Slightly stronger than MD5, still outdated (40 hex chars)\n"
             "  • SHA-256 — Part of SHA-2 family, used in modern systems (64 hex chars)\n"
             "  • bcrypt — Slow by design, used for password storage\n"
             "  • NTLM — Used by Windows for password authentication"),

            ("📖 What is a Wordlist?",
             "A wordlist is simply a text file with one word per line — typically containing common "
             "passwords, dictionary words, names, or previously leaked credentials. Tools like Hashcat, "
             "John the Ripper, and Hydra use wordlists to try each entry against a target.\n\n"
             "Famous wordlists:\n"
             "  • rockyou.txt — 14 million leaked passwords from the RockYou breach\n"
             "  • SecLists — A collection of wordlists for fuzzing, passwords, usernames, etc.\n"
             "  • dirb/common.txt — Common web directory names for brute-forcing\n\n"
             "The quality of your wordlist directly affects your success rate. A targeted wordlist "
             "built from recon (company names, employee names, patterns) is often more effective than "
             "a generic one."),

            ("💉 What is SQL Injection (SQLi)?",
             "SQL Injection happens when a web app builds database queries by directly inserting user "
             "input into SQL statements. An attacker can inject their own SQL code to:\n\n"
             "  • Bypass login forms (e.g. ' OR '1'='1' --)\n"
             "  • Extract entire databases (UNION SELECT attacks)\n"
             "  • Modify or delete data (DROP TABLE, UPDATE)\n"
             "  • Read server files or execute OS commands (in some databases)\n\n"
             "SQLi is consistently ranked #1 in the OWASP Top 10 web vulnerabilities. "
             "Prevention: use parameterised queries / prepared statements — never concatenate user "
             "input into SQL strings."),

            ("🌐 What is Cross-Site Scripting (XSS)?",
             "XSS occurs when a web application includes untrusted user input in its HTML output "
             "without proper sanitisation. An attacker can inject JavaScript that runs in the victim's "
             "browser.\n\n"
             "Types of XSS:\n"
             "  • Reflected — payload is in the URL/request, reflected back in the response\n"
             "  • Stored — payload is saved on the server (e.g. in a comment) and served to all users\n"
             "  • DOM-based — payload manipulates the page's JavaScript directly\n\n"
             "Impact: steal cookies/sessions, redirect users, keylog inputs, deface pages, "
             "deliver malware. Prevention: escape all output, use Content-Security-Policy headers."),

            ("📂 What is Directory Traversal?",
             "Directory traversal (path traversal) exploits web apps that use user input to access "
             "files on the server. By injecting sequences like ../ an attacker can escape the intended "
             "directory and read sensitive system files.\n\n"
             "Common targets:\n"
             "  • /etc/passwd — Linux user accounts\n"
             "  • /etc/shadow — Password hashes (if readable)\n"
             "  • Web app config files — database credentials, API keys\n"
             "  • Application source code\n\n"
             "Prevention: validate and sanitise file paths, use a whitelist of allowed files, "
             "never use user input directly in file operations."),

            ("⌨️ What is Command Injection?",
             "Command injection happens when a web app passes user input to a system shell (e.g. "
             "os.system(), subprocess with shell=True). Attackers chain extra commands using:\n\n"
             "  • ; (sequential execution)\n"
             "  • && (execute if previous succeeds)\n"
             "  • || (execute if previous fails)\n"
             "  • | (pipe output)\n"
             "  • ` ` or $() (command substitution)\n\n"
             "Impact: full server compromise — read files, create backdoors, pivot to other hosts. "
             "This lab simulates command injection safely — no real commands are executed."),

            ("🔑 What is IDOR?",
             "Insecure Direct Object Reference (IDOR) is when an application exposes internal "
             "identifiers (user IDs, file names, database keys) in URLs or API requests without "
             "checking if the current user is authorised to access that resource.\n\n"
             "Example: /profile/3 shows your profile, but changing it to /profile/1 shows the "
             "admin's profile including sensitive data.\n\n"
             "Prevention: always check authorisation server-side — don't rely on users not guessing "
             "other IDs. Use indirect references or UUIDs instead of sequential integers."),

            ("🔨 What is Hashcat?",
             "Hashcat is the world's fastest password recovery tool. It leverages your GPU to test "
             "billions of password candidates per second against password hashes.\n\n"
             "Attack modes:\n"
             "  • Dictionary (-a 0) — tries every word in a wordlist\n"
             "  • Combinator (-a 1) — combines words from two wordlists\n"
             "  • Brute-force/Mask (-a 3) — tries all combinations matching a pattern\n"
             "  • Rule-based — applies transformations (capitalize, append numbers, leet speak)\n\n"
             "The -m flag sets the hash type: 0=MD5, 100=SHA1, 1000=NTLM, 1800=sha512crypt, etc."),

            ("🔓 What is John the Ripper?",
             "John the Ripper (often just 'john') is a classic open-source password cracker. "
             "While hashcat excels on GPU, John is versatile and works well on CPU.\n\n"
             "Key features:\n"
             "  • Auto-detects hash formats\n"
             "  • Supports 300+ hash types\n"
             "  • Can crack password-protected archives (ZIP, RAR, 7z, PDF)\n"
             "  • Built-in rules engine for password mangling\n"
             "  • Stores cracked passwords in ~/.john/john.pot"),

            ("🌊 What is Hydra?",
             "Hydra is a parallelised network login cracker. Unlike hashcat/john which work on "
             "hash files, Hydra attacks live services by trying credentials over the network.\n\n"
             "Supported protocols include:\n"
             "  • HTTP/HTTPS (forms, basic auth)\n"
             "  • SSH, FTP, Telnet\n"
             "  • MySQL, PostgreSQL, MSSQL\n"
             "  • SMB, RDP, VNC\n"
             "  • SMTP, POP3, IMAP\n\n"
             "Hydra sends actual login attempts — it's noisy and detectable. Use it responsibly."),

            ("🗺️ What is Nmap?",
             "Nmap (Network Mapper) is the standard tool for network discovery and port scanning. "
             "It's usually the first tool a pentester runs.\n\n"
             "Common scan types:\n"
             "  • -sS — SYN scan (stealthy, default with root)\n"
             "  • -sV — Version detection (identify service versions)\n"
             "  • -O — OS detection\n"
             "  • -sC — Run default NSE scripts\n"
             "  • -A — Aggressive (OS + version + scripts + traceroute)\n\n"
             "Nmap also has a scripting engine (NSE) with hundreds of scripts for vulnerability "
             "detection, brute forcing, and more."),

            ("🔍 What is SQLMap?",
             "SQLMap automates the detection and exploitation of SQL injection flaws. Point it "
             "at a URL with parameters and it will:\n\n"
             "  • Test all parameters for injection\n"
             "  • Determine the DBMS type (MySQL, PostgreSQL, SQLite, etc.)\n"
             "  • Enumerate databases, tables, and columns\n"
             "  • Dump data from tables\n"
             "  • Read/write files on the server (in some cases)\n"
             "  • Attempt OS command execution\n\n"
             "It's incredibly powerful but noisy — in real pentests, use --risk and --level carefully."),

            ("📁 What is Gobuster?",
             "Gobuster is a fast directory/file brute-forcer written in Go. It sends HTTP requests "
             "for paths from a wordlist to discover hidden pages, APIs, and files.\n\n"
             "Modes:\n"
             "  • dir — Directory/file brute-forcing\n"
             "  • dns — DNS subdomain brute-forcing\n"
             "  • vhost — Virtual host discovery\n"
             "  • fuzz — Generic fuzzing\n\n"
             "Gobuster is faster than alternatives like dirb because it uses Go's concurrency model."),

            ("🛡️ What is Nikto?",
             "Nikto is a web server scanner that checks for:\n\n"
             "  • Over 6700 potentially dangerous files/programs\n"
             "  • Outdated server software versions\n"
             "  • Server configuration problems\n"
             "  • Missing security headers\n"
             "  • Default files and installations\n\n"
             "Nikto is intentionally noisy (not stealthy) — it's designed for comprehensive "
             "coverage rather than evasion. It's great for getting a quick overview of a web "
             "server's security posture."),

            ("🚩 What are Flags?",
             "In Capture The Flag (CTF) challenges, a flag is a secret string hidden somewhere "
             "that proves you successfully completed the challenge. In SnakeSys, flags follow the "
             "format FLAG{description_here}.\n\n"
             "When you exploit a vulnerability correctly, you'll find a flag. Submit it on the "
             "web dashboard to track your progress. The goal is to find all 6 flags!"),
        ]

        for title, body in concepts:
            # Section card
            sec = tk.Frame(inner, bg="#161b22", highlightbackground="#30363d",
                          highlightthickness=1, padx=14, pady=12)
            sec.pack(fill="x", padx=20, pady=6)
            tk.Label(sec, text=title, bg="#161b22", fg="#58a6ff",
                     font=(FONT, 13, "bold"), anchor="w").pack(anchor="w", pady=(0, 6))
            tk.Label(sec, text=body, bg="#161b22", fg="#c9d1d9",
                     font=FONT_BODY, wraplength=700, justify="left", anchor="w").pack(
                anchor="w", fill="x")

        # Footer
        tk.Label(inner, text="Built with Python, Tkinter & Flask — 100% offline, 100% safe.",
                 bg="#0d1117", fg="#484f58", font=(FONT, 9)).pack(anchor="w", padx=20, pady=(16, 20))

        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _build_challenges(self, parent):
        canvas = tk.Canvas(parent, bg="#0d1117", highlightthickness=0)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)
        canvas_win = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")

        def _on_frame_configure(e):
            canvas.configure(scrollregion=canvas.bbox("all"))
        def _on_canvas_configure(e):
            canvas.itemconfigure(canvas_win, width=e.width)
        scroll_frame.bind("<Configure>", _on_frame_configure)
        canvas.bind("<Configure>", _on_canvas_configure)
        canvas.configure(yscrollcommand=scrollbar.set)

        # Mouse-wheel scrolling (only when mouse is over this canvas)
        def _on_mousewheel(e):
            canvas.yview_scroll(-1 if e.num == 4 else 1, "units")
        def _bind_scroll(e):
            canvas.bind_all("<Button-4>", _on_mousewheel)
            canvas.bind_all("<Button-5>", _on_mousewheel)
        def _unbind_scroll(e):
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")
        canvas.bind("<Enter>", _bind_scroll)
        canvas.bind("<Leave>", _unbind_scroll)

        # ----- Walkthrough data -----
        WALKTHROUGHS = {
            "SQL Injection — Login Bypass": {
                "what": (
                    "SQL Injection is a code-injection technique that exploits a vulnerability in an application's "
                    "database layer. When user input is directly concatenated into SQL queries without sanitisation, "
                    "an attacker can manipulate the query logic to bypass authentication, extract data, or even "
                    "modify/delete records."
                ),
                "used_for": (
                    "In real-world pentests, SQL injection is used to:\n"
                    "  • Bypass login forms and gain unauthorised access\n"
                    "  • Dump entire databases (usernames, passwords, credit cards)\n"
                    "  • Escalate privileges from a normal user to admin\n"
                    "  • Read/write files on the server in some configurations"
                ),
                "steps": (
                    "1. Open the Login page from the web lab\n"
                    "2. Try a normal login first — it should fail\n"
                    "3. In the username field, enter a payload that breaks the SQL logic\n"
                    "4. The goal is to make the WHERE clause always true\n"
                    "5. If successful, you'll see the admin flag"
                ),
                "hint": "Try: ' OR '1'='1' --  as the username (with any password).",
                "flag": "FLAG{admin_access_granted}",
            },
            "SQL Injection — Product Search": {
                "what": (
                    "This is a second-order SQL Injection via a search feature. The search query is directly "
                    "interpolated into a LIKE clause, allowing UNION-based injection to extract columns "
                    "that aren't normally shown in the results."
                ),
                "used_for": (
                    "UNION-based SQL injection is used to:\n"
                    "  • Extract hidden columns (internal notes, secrets)\n"
                    "  • Enumerate table structures\n"
                    "  • Dump data from completely different tables\n"
                    "  • Discover database version and configuration"
                ),
                "steps": (
                    "1. Open the Product Search page\n"
                    "2. Search for a normal product name — observe the 4 columns returned\n"
                    "3. Craft a UNION SELECT to match those 4 columns\n"
                    "4. Target the secret_note column which contains flags"
                ),
                "hint": "Try: ' UNION SELECT 1,secret_note,3,4 FROM products--",
                "flag": "FLAG{sql_injection_master}",
            },
            "Reflected XSS": {
                "what": (
                    "Cross-Site Scripting (XSS) occurs when a web application includes untrusted data in its "
                    "output without proper escaping. Reflected XSS means the malicious script is part of the "
                    "request (e.g. in a URL parameter) and reflected back in the response."
                ),
                "used_for": (
                    "In pentesting, XSS is used to:\n"
                    "  • Steal session cookies and hijack accounts\n"
                    "  • Redirect users to phishing pages\n"
                    "  • Deface web pages\n"
                    "  • Deliver browser-based exploits\n"
                    "  • Keylog user inputs on the page"
                ),
                "steps": (
                    "1. Open the Greet page — notice the ?name= parameter in the URL\n"
                    "2. Try changing the name value to plain text first\n"
                    "3. Now try injecting HTML tags (e.g. <b>test</b>)\n"
                    "4. Escalate to a script tag to trigger an alert box"
                ),
                "hint": "Try: /greet?name=<script>alert('XSS')</script>",
                "flag": "FLAG{xss_popup_pwned}",
            },
            "Directory Traversal": {
                "what": (
                    "Directory Traversal (also called Path Traversal) exploits insufficient input validation "
                    "on file paths. By using sequences like ../ an attacker can escape the intended directory "
                    "and read sensitive files on the system."
                ),
                "used_for": (
                    "In pentesting, directory traversal is used to:\n"
                    "  • Read /etc/passwd, /etc/shadow, configuration files\n"
                    "  • Access application source code\n"
                    "  • Find credentials stored in config files\n"
                    "  • Map the server's filesystem structure"
                ),
                "steps": (
                    "1. Open the File Server page\n"
                    "2. Browse the listed files normally\n"
                    "3. Look at the ?file= parameter in the URL\n"
                    "4. Try accessing files outside the listed ones\n"
                    "5. Think about hidden directories like 'secret/'"
                ),
                "hint": "Try: ?file=secret/flag.txt  or  ?file=../../../etc/passwd",
                "flag": "FLAG{directory_traversal_win}",
            },
            "Command Injection": {
                "what": (
                    "Command Injection occurs when an application passes unsafe user input to a system shell. "
                    "Attackers can chain additional commands using separators like ; && || | etc. "
                    "This lab simulates it safely — no real commands are executed."
                ),
                "used_for": (
                    "In pentesting, command injection is used to:\n"
                    "  • Execute arbitrary system commands\n"
                    "  • Spawn reverse shells for remote access\n"
                    "  • Read sensitive files (cat /etc/passwd)\n"
                    "  • Pivot to other systems on the network\n"
                    "  • Install backdoors"
                ),
                "steps": (
                    "1. Open the Ping Tool page\n"
                    "2. Enter a normal IP like 127.0.0.1\n"
                    "3. Now try appending a command separator and another command\n"
                    "4. Try commands like: whoami, id, ls, cat flag.txt"
                ),
                "hint": "Try: 127.0.0.1; cat flag.txt",
                "flag": "FLAG{command_injection_success}",
            },
            "IDOR — Profile Access": {
                "what": (
                    "Insecure Direct Object Reference (IDOR) occurs when an application exposes internal "
                    "object IDs (like user IDs, file IDs) in URLs or parameters without proper authorisation "
                    "checks. Attackers can simply change the ID to access other users' data."
                ),
                "used_for": (
                    "In pentesting, IDOR is used to:\n"
                    "  • Access other users' profiles and private data\n"
                    "  • View admin dashboards without authorisation\n"
                    "  • Download other users' files\n"
                    "  • Modify or delete other users' resources"
                ),
                "steps": (
                    "1. Open the Profile page — you land on /profile/3 (a regular user)\n"
                    "2. Notice the user ID in the URL\n"
                    "3. Try changing it to other numbers\n"
                    "4. The admin is typically user ID 1"
                ),
                "hint": "Try: /profile/1 — the admin profile reveals a flag.",
                "flag": "FLAG{insecure_direct_object_ref}",
            },
            "Hashcat — MD5 Dictionary Attack": {
                "what": (
                    "Hashcat is the world's fastest password recovery tool. It uses your GPU to crack hashed "
                    "passwords at billions of guesses per second. A dictionary attack compares hashes against "
                    "a precomputed list of common passwords."
                ),
                "used_for": (
                    "In pentesting, hashcat is used to:\n"
                    "  • Crack password hashes found in database dumps\n"
                    "  • Test password policy strength\n"
                    "  • Recover Wi-Fi handshake passwords (WPA/WPA2)\n"
                    "  • Audit Active Directory password hashes"
                ),
                "steps": (
                    "1. Go to the Wordlists tab → click Generate Hashes & Generate Wordlist\n"
                    "2. Switch to the Hashcat tab\n"
                    "3. Enter args: -m 0 -a 0 sample_hashes.txt wordlist.txt\n"
                    "4. -m 0 = MD5 hash type, -a 0 = dictionary attack mode\n"
                    "5. Run and check how many hashes get cracked"
                ),
                "hint": "Make sure you generate the files in the Wordlists tab first. The -m flag sets hash type (0=MD5).",
            },
            "Hashcat — Brute Force Attack": {
                "what": (
                    "A brute force (mask) attack in hashcat tries every possible combination matching a pattern. "
                    "?l = lowercase letter, ?u = uppercase, ?d = digit, ?s = special character. "
                    "This is slower than dictionary attacks but can find passwords not in any wordlist."
                ),
                "used_for": (
                    "Mask attacks are used when:\n"
                    "  • You know the password length/pattern\n"
                    "  • Dictionary attacks failed\n"
                    "  • Testing if short passwords are in use\n"
                    "  • Cracking PINs or simple patterns"
                ),
                "steps": (
                    "1. Generate hashes from the Wordlists tab\n"
                    "2. Switch to the Hashcat tab\n"
                    "3. Enter args: -m 0 -a 3 sample_hashes.txt ?l?l?l?l?l?l\n"
                    "4. -a 3 = mask/brute-force mode\n"
                    "5. ?l?l?l?l?l?l tries all 6-character lowercase passwords"
                ),
                "hint": "The mask ?l?l?l?l?l covers 5 chars. 'admin' is 5 letters — adjust your mask length!",
            },
            "John the Ripper — Crack MD5 Hashes": {
                "what": (
                    "John the Ripper is a classic open-source password cracker. It supports hundreds of hash "
                    "formats and can use wordlists, rules, and incremental modes. It's often the go-to tool "
                    "when you have a hash file to crack."
                ),
                "used_for": (
                    "In pentesting, John is used to:\n"
                    "  • Crack Linux /etc/shadow hashes\n"
                    "  • Break password-protected ZIP/RAR/PDF files\n"
                    "  • Audit password strength across an organisation\n"
                    "  • Crack SSH keys with passphrases"
                ),
                "steps": (
                    "1. Generate hashes & wordlist from the Wordlists tab\n"
                    "2. Switch to the John tab\n"
                    "3. Enter args: --format=raw-md5 --wordlist=wordlist.txt sample_hashes.txt\n"
                    "4. --format tells John the hash type\n"
                    "5. John will show cracked passwords as it finds them"
                ),
                "hint": "Use --format=raw-md5 so John knows the hash type. Without it, auto-detection may pick the wrong format.",
            },
            "John the Ripper — Show Cracked": {
                "what": (
                    "After John cracks passwords, it stores them in a 'pot file' (~/.john/john.pot). "
                    "The --show flag reads this file and displays all previously cracked passwords "
                    "matched against the original hash file."
                ),
                "used_for": (
                    "Reviewing cracked results to:\n"
                    "  • Generate a pentest report of weak passwords\n"
                    "  • Compare cracked count vs total (e.g. '12 of 15 cracked')\n"
                    "  • Extract plaintext passwords for further testing"
                ),
                "steps": (
                    "1. Make sure you've already run a cracking session first\n"
                    "2. In the John tab enter: --format=raw-md5 --show sample_hashes.txt\n"
                    "3. Review the output — it shows hash:password pairs\n"
                    "4. The last line shows 'X password hashes cracked, Y left'"
                ),
                "hint": "If --show returns nothing, you haven't cracked any yet. Run the dictionary attack first.",
            },
            "Hydra — Brute Force Web Login": {
                "what": (
                    "Hydra is a fast, parallelised network login cracker. It supports dozens of protocols "
                    "including HTTP, FTP, SSH, SMB, MySQL and more. For web forms, it can brute-force both "
                    "GET and POST login forms."
                ),
                "used_for": (
                    "In pentesting, Hydra is used to:\n"
                    "  • Brute-force web application login forms\n"
                    "  • Test SSH/FTP credentials at scale\n"
                    "  • Attack database logins (MySQL, PostgreSQL)\n"
                    "  • Test for default/weak credentials on services"
                ),
                "steps": (
                    "1. Start the lab server from the Server tab\n"
                    "2. Switch to the Hydra tab\n"
                    "3. Enter args:\n"
                    '   -l admin -P wordlist.txt 127.0.0.1 http-post-form\n'
                    '   "/login:username=^USER^&password=^PASS^:Invalid"\n'
                    "4. -l admin = try username 'admin'\n"
                    "5. -P wordlist.txt = password list to try\n"
                    "6. The last part defines the form fields and failure string"
                ),
                "hint": "The failure string 'Invalid' must match what the server returns on bad login. Check the login page's error message.",
            },
            "SQLMap — Automated SQL Injection": {
                "what": (
                    "SQLMap is an automated SQL injection and database takeover tool. Give it a URL with a "
                    "parameter and it will test for injection, determine the DBMS, and can dump the entire "
                    "database — tables, columns, and data."
                ),
                "used_for": (
                    "In pentesting, SQLMap is used to:\n"
                    "  • Automatically detect and exploit SQL injection\n"
                    "  • Dump database contents (users, passwords, flags)\n"
                    "  • Enumerate tables and columns\n"
                    "  • Read/write files via SQL injection\n"
                    "  • Get OS shell access in advanced cases"
                ),
                "steps": (
                    "1. Start the lab server\n"
                    "2. Switch to the SQLMap tab\n"
                    '3. Enter args: -u "http://127.0.0.1:5000/search?q=test" --batch --dump\n'
                    "4. --batch = don't ask questions, use defaults\n"
                    "5. --dump = extract all data from found tables\n"
                    "6. Watch SQLMap find the injection and dump the products table"
                ),
                "hint": "The ?q= parameter on /search is injectable. SQLMap's --dump will reveal the secret_note column with flags.",
            },
            "Nmap — Service Fingerprinting": {
                "what": (
                    "Nmap (Network Mapper) is the most widely used port scanner and network discovery tool. "
                    "It can identify open ports, running services, OS versions, and potential vulnerabilities "
                    "on target hosts."
                ),
                "used_for": (
                    "In pentesting, Nmap is used to:\n"
                    "  • Discover live hosts on a network\n"
                    "  • Identify open ports and running services\n"
                    "  • Fingerprint OS and service versions\n"
                    "  • Run vulnerability detection scripts (NSE)\n"
                    "  • Map network topology"
                ),
                "steps": (
                    "1. Start the lab server\n"
                    "2. Switch to the Nmap tab\n"
                    "3. Use the Quick Scan button or enter: -sV -p 5000 127.0.0.1\n"
                    "4. -sV = version detection\n"
                    "5. Check what service and version Nmap reports"
                ),
                "hint": "Try -sV for version detection. The lab runs on port 5000 — scan just that port for fast results.",
            },
            "Gobuster — Directory Discovery": {
                "what": (
                    "Gobuster is a directory/file brute-forcing tool. It sends HTTP requests for common "
                    "paths (from a wordlist) and reports which ones exist. It's written in Go and very fast."
                ),
                "used_for": (
                    "In pentesting, Gobuster is used to:\n"
                    "  • Find hidden admin panels (/admin, /dashboard)\n"
                    "  • Discover backup files (.bak, .old)\n"
                    "  • Locate API endpoints\n"
                    "  • Find configuration files left exposed"
                ),
                "steps": (
                    "1. Start the lab server\n"
                    "2. Switch to the Gobuster tab\n"
                    "3. Enter args: dir -u http://127.0.0.1:5000 -w wordlist.txt\n"
                    "4. 'dir' = directory brute-force mode\n"
                    "5. -w = wordlist file\n"
                    "6. Review found paths like /login, /search, /files, /ping"
                ),
                "hint": "For better results, use a real wordlist like /usr/share/wordlists/dirb/common.txt (if installed).",
            },
            "Nikto — Vulnerability Scan": {
                "what": (
                    "Nikto is an open-source web server scanner. It checks for dangerous files, outdated "
                    "server software, version-specific vulnerabilities, and server configuration issues. "
                    "It performs over 6700 checks."
                ),
                "used_for": (
                    "In pentesting, Nikto is used to:\n"
                    "  • Quickly identify known vulnerabilities in web servers\n"
                    "  • Check for misconfigured headers (X-Frame-Options, etc.)\n"
                    "  • Find default files and scripts left on the server\n"
                    "  • Detect outdated software versions"
                ),
                "steps": (
                    "1. Start the lab server\n"
                    "2. Switch to the Nikto tab\n"
                    "3. Enter args: -h http://127.0.0.1:5000\n"
                    "4. Let the scan run — it may take a minute\n"
                    "5. Review the findings for vulnerabilities and misconfigurations"
                ),
                "hint": "Nikto will flag missing security headers and server info disclosure. Use -Tuning to focus on specific test categories.",
            },
        }

        # --- Expandable card helper ---
        ANIM_STEPS = 12
        ANIM_MS = 16  # ~60fps

        def _build_detail_content(detail_frame, info):
            """Populate the hidden detail area inside a card."""
            sections = [
                ("📖  What is this?", info["what"]),
                ("🎯  What's it used for?", info["used_for"]),
                ("📋  Steps", info["steps"]),
            ]
            for heading, body in sections:
                tk.Label(detail_frame, text=heading, bg="#1c2129", fg="#f0f6fc",
                         font=(FONT, 11, "bold"), anchor="w").pack(anchor="w", fill="x", pady=(8, 2))
                tk.Label(detail_frame, text=body, bg="#1c2129", fg="#8b949e",
                         font=FONT_BODY, wraplength=700, justify="left", anchor="w").pack(
                    anchor="w", fill="x", padx=(12, 4))

            # Hint toggle
            hint_lbl = tk.Label(detail_frame, text="", bg="#1c2129", fg="#d29922",
                                font=FONT_BODY, wraplength=680, justify="left", anchor="w",
                                padx=12, pady=6)

            def _toggle_hint():
                if hint_lbl.winfo_viewable():
                    hint_lbl.pack_forget()
                    hint_btn.configure(text="💡 Show Hint")
                else:
                    hint_lbl.configure(text=info["hint"])
                    hint_lbl.pack(fill="x", padx=(12, 4), pady=(2, 0))
                    hint_btn.configure(text="💡 Hide Hint")

            hint_btn = tk.Button(detail_frame, text="💡 Show Hint", bg="#1c2129", fg="#d29922",
                                 font=(FONT, 9), relief="flat", cursor="hand2",
                                 activeforeground="#d29922", activebackground="#1c2129",
                                 command=_toggle_hint)
            hint_btn.pack(anchor="w", pady=(6, 0))

            if "flag" in info:
                ff = tk.Frame(detail_frame, bg="#1c2129")
                ff.pack(anchor="w", fill="x", pady=(6, 4))
                tk.Label(ff, text="🚩 Flag: ", bg="#1c2129", fg="#3fb950",
                         font=(FONT, 10)).pack(side="left")
                tk.Label(ff, text=info["flag"], bg="#1c2129", fg="#3fb950",
                         font=(FONT, 10, "bold")).pack(side="left")

        def _animate_expand(detail_frame, target_h, step=0):
            frac = (step + 1) / ANIM_STEPS
            # ease-out cubic
            frac = 1 - (1 - frac) ** 3
            h = int(target_h * frac)
            detail_frame.configure(height=h)
            if step + 1 < ANIM_STEPS:
                detail_frame.after(ANIM_MS, _animate_expand, detail_frame, target_h, step + 1)
            else:
                detail_frame.pack_propagate(True)

        def _animate_collapse(detail_frame, start_h, step=0):
            frac = (step + 1) / ANIM_STEPS
            frac = 1 - (1 - frac) ** 3
            h = int(start_h * (1 - frac))
            if h < 1:
                h = 1
            detail_frame.configure(height=h)
            if step + 1 < ANIM_STEPS:
                detail_frame.after(ANIM_MS, _animate_collapse, detail_frame, start_h, step + 1)
            else:
                detail_frame.pack_forget()

        def _toggle_card(card_data):
            detail_frame = card_data["detail"]
            if card_data["expanded"]:
                # Collapse
                card_data["expanded"] = False
                card_data["arrow"].configure(text="▸")
                card_data["card"].configure(highlightbackground="#30363d")
                cur_h = detail_frame.winfo_height()
                detail_frame.pack_propagate(False)
                _animate_collapse(detail_frame, cur_h)
            else:
                # Expand
                card_data["expanded"] = True
                card_data["arrow"].configure(text="▾")
                card_data["card"].configure(highlightbackground="#58a6ff")
                detail_frame.pack(fill="x", padx=(4, 4), pady=(4, 6))
                detail_frame.update_idletasks()
                target_h = detail_frame.winfo_reqheight()
                detail_frame.pack_propagate(False)
                detail_frame.configure(height=1)
                _animate_expand(detail_frame, target_h)

        def _make_expandable(card_frame, card_data):
            def _on_click(e):
                _toggle_card(card_data)
            def _on_enter(e):
                if not card_data["expanded"]:
                    card_frame.configure(highlightbackground="#58a6ff")
            def _on_leave(e):
                if not card_data["expanded"]:
                    card_frame.configure(highlightbackground="#30363d")
            for w in [card_frame] + list(card_frame.winfo_children()):
                w.bind("<Button-1>", _on_click)
                w.configure(cursor="hand2")
                w.bind("<Enter>", _on_enter)
                w.bind("<Leave>", _on_leave)
                if hasattr(w, 'winfo_children'):
                    for child in w.winfo_children():
                        child.bind("<Button-1>", _on_click)
                        child.configure(cursor="hand2")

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

        tool_challenges = [
            ("Hashcat — MD5 Dictionary Attack",
             "Go to Wordlists tab → generate hashes & wordlist. Then in the Hashcat tab run:\n"
             "  -m 0 -a 0 sample_hashes.txt wordlist.txt",
             "Difficulty: Easy", "hashcat"),
            ("Hashcat — Brute Force Attack",
             "Try brute-forcing short passwords with mask attack:\n"
             "  -m 0 -a 3 sample_hashes.txt ?l?l?l?l?l?l",
             "Difficulty: Medium", "hashcat"),
            ("John the Ripper — Crack MD5 Hashes",
             "Go to Wordlists tab → generate hashes. Then in the John tab run:\n"
             "  --format=raw-md5 --wordlist=wordlist.txt sample_hashes.txt",
             "Difficulty: Easy", "john"),
            ("John the Ripper — Show Cracked",
             "After cracking, view results with:\n"
             "  --format=raw-md5 --show sample_hashes.txt",
             "Difficulty: Easy", "john"),
            ("Hydra — Brute Force Web Login",
             "Start the lab server, then in the Hydra tab run:\n"
             '  -l admin -P wordlist.txt 127.0.0.1 http-post-form "/login:..."',
             "Difficulty: Medium", "hydra"),
            ("SQLMap — Automated SQL Injection",
             "Start the lab server, then in the SQLMap tab run:\n"
             '  -u "http://127.0.0.1:5000/search?q=test" --batch --dump',
             "Difficulty: Easy", "sqlmap"),
            ("Nmap — Service Fingerprinting",
             "Use the Nmap tab's Quick Scan to identify services on localhost.",
             "Difficulty: Easy", "nmap"),
            ("Gobuster — Directory Discovery",
             "Start the lab server, then in the Gobuster tab run:\n"
             "  dir -u http://127.0.0.1:5000 -w wordlist.txt",
             "Difficulty: Easy", "gobuster"),
            ("Nikto — Vulnerability Scan",
             "Start the lab server, then in the Nikto tab run:\n"
             "  -h http://127.0.0.1:5000",
             "Difficulty: Easy", "nikto"),
        ]

        TOOL_COLORS = {
            "hashcat": "#f97583", "john": "#f97583", "hydra": "#d2a8ff",
            "sqlmap": "#79c0ff", "nmap": "#56d364", "gobuster": "#56d364",
            "nikto": "#56d364",
        }

        # --- Section: Tool Challenges ---
        sep1 = tk.Frame(scroll_frame, bg="#0d1117")
        sep1.pack(fill="x", padx=10, pady=(15, 5))
        tk.Label(sep1, text="──── 🔧 Tool Challenges ────", bg="#0d1117", fg="#58a6ff",
                 font=FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(sep1, text="Click any card to expand the walkthrough.",
                 bg="#0d1117", fg="#484f58", font=FONT_BODY).pack(anchor="w")

        for title, desc, diff, tool in tool_challenges:
            card = tk.Frame(scroll_frame, bg="#161b22", highlightbackground="#30363d",
                           highlightthickness=1, padx=12, pady=10)
            card.pack(fill="x", padx=10, pady=4)

            top = tk.Frame(card, bg="#161b22")
            top.pack(fill="x")

            arrow = tk.Label(top, text="▸", bg="#161b22", fg="#58a6ff", font=(FONT, 12))
            arrow.pack(side="left", padx=(0, 6))

            badge_color = TOOL_COLORS.get(tool, "#58a6ff")
            tk.Label(top, text=f" {tool} ", bg="#161b22", fg=badge_color,
                     font=(FONT, 8)).pack(side="left", padx=(0, 8))
            tk.Label(top, text=title, bg="#161b22", fg="#f0f6fc",
                     font=FONT_CARD_TITLE).pack(side="left")
            tk.Label(top, text=diff, bg="#161b22", fg="#8b949e",
                     font=FONT_BODY).pack(side="right")

            tk.Label(card, text=desc, bg="#161b22", fg="#8b949e",
                     font=FONT_BODY, anchor="w", justify="left").pack(fill="x", pady=(4, 2))

            detail = tk.Frame(card, bg="#1c2129", padx=8, pady=6)
            info = WALKTHROUGHS.get(title)
            if info:
                _build_detail_content(detail, info)

            card_data = {"detail": detail, "expanded": False, "arrow": arrow, "card": card}
            _make_expandable(card, card_data)

        # --- Section: Web Challenges ---
        sep0 = tk.Frame(scroll_frame, bg="#0d1117")
        sep0.pack(fill="x", padx=10, pady=(15, 5))
        tk.Label(sep0, text="──── 🌐 Web Challenges ────", bg="#0d1117", fg="#58a6ff",
                 font=FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(sep0, text="Click any card to expand the walkthrough.",
                 bg="#0d1117", fg="#484f58", font=FONT_BODY).pack(anchor="w")

        for title, path, desc, diff, _cat in challenges:
            card = tk.Frame(scroll_frame, bg="#161b22", highlightbackground="#30363d",
                           highlightthickness=1, padx=12, pady=10)
            card.pack(fill="x", padx=10, pady=4)

            top = tk.Frame(card, bg="#161b22")
            top.pack(fill="x")

            arrow = tk.Label(top, text="▸", bg="#161b22", fg="#58a6ff", font=(FONT, 12))
            arrow.pack(side="left", padx=(0, 6))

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

            detail = tk.Frame(card, bg="#1c2129", padx=8, pady=6)
            info = WALKTHROUGHS.get(title)
            if info:
                _build_detail_content(detail, info)

            card_data = {"detail": detail, "expanded": False, "arrow": arrow, "card": card}
            _make_expandable(card, card_data)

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
