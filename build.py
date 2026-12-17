from pathlib import Path
import os
import subprocess
import sys
from PySide6.QtWidgets import QApplication
from widgets import icon

base = Path(__file__).resolve().parent
os.chdir(base)
app = QApplication([])
out = base / "build"
out.mkdir(exist_ok=True)
ico = out / "coffee.ico"
icon("coffee").pixmap(96, 96).save(str(ico), "ICO")
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed",
                "--onefile", "--name", "CoffeeNet", "--icon", str(ico),
                "--add-data", "schema.sql;.", "--add-data", "down.svg;.",
                "--hidden-import", "sqlalchemy.dialects.postgresql.psycopg2",
                "--exclude-module", "PyQt6", "--exclude-module", "PyQt5",
                "--exclude-module", "numpy", "--exclude-module", "PIL",
                "--exclude-module", "matplotlib", "--exclude-module", "tkinter", "main.py"], check=True)

