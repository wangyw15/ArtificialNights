#!/usr/bin/env python3
"""干员专属增量行为钩子集合（导入本包即可自动注册全部子类）。"""

from .aglna2 import Aglna2Hook
from .ash import AshHook
from .blaze import BlazeHook
from .eyja import EyjaHook
from .hsgma2 import Hsgma2Hook
from .kalts2 import Kalts2Hook
from .lemuen import LemuenHook
from .sakiko import SakikoHook
from .sbell2 import Sbell2Hook
from .shining import ShiningHook
from .surtr import SurtrHook

__all__ = [
    "Aglna2Hook",
    "AshHook",
    "BlazeHook",
    "EyjaHook",
    "Hsgma2Hook",
    "Kalts2Hook",
    "LemuenHook",
    "SakikoHook",
    "Sbell2Hook",
    "ShiningHook",
    "SurtrHook",
]
