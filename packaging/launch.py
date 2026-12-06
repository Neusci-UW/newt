# What the installed NEWT runs: python -m newt, as a script PyInstaller can start from.
import sys

from newt.__main__ import main

sys.exit(main())
