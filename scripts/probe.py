"""Harmless stand-in for a script you want to inspect in a disposable VM."""

import platform
import socket
from pathlib import Path

print(f"Python {platform.python_version()} on {platform.system()}")
print(
    f"Can I see untrusted.py in the working directory? {Path('untrusted.py').is_file()}"
)
print("Network interfaces", ", ".join(name for _, name in socket.if_nameindex()))
