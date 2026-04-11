#!/usr/bin/env python3
"""SnakeSys — Local Pentest Practice Lab. Launch this to start the GUI."""

import sys
import os

# Ensure the project directory is on the path
if getattr(sys, 'frozen', False):
    sys.path.insert(0, sys._MEIPASS)
else:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gui import SnakeSysApp

if __name__ == "__main__":
    app = SnakeSysApp()
    app.mainloop()
