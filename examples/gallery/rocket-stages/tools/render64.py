"""The manimvox command with Cycles finals at 64 samples instead of manimvox's 128, as this video was rendered: about
half the time on its slowest shot, with barely more flicker.

    python tools/render64.py render ep01 --where local
"""
import sys

from manimvox.cli import main
from manimvox.shots import engines

engines.BLENDER["final"]["samples"] = 64
sys.exit(main())
