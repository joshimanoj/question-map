#!/usr/bin/env python3
"""Preserve the previously approved hook command while forwarding to opt-in tracking."""

from __future__ import annotations

import os
import sys
from pathlib import Path


target = Path(__file__).with_name("question_map.py")
os.execv(sys.executable, [sys.executable, str(target), "hook-stop"])
