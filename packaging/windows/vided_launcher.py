"""Entry point PyInstaller freezes into VidEd.exe."""

import sys

from vided.app import main

sys.exit(main())
