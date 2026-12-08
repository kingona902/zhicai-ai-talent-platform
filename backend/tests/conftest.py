# -*- coding: utf-8 -*-
"""测试进程使用独立 SQLite，避免写到本地演示库。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_root = Path(tempfile.mkdtemp(prefix="zhicai-pytest-"))
os.environ["DATABASE_URL_MAIN"] = f"sqlite+aiosqlite:///{_root / 'test.db'}"
os.environ["DATABASE_URL_ANALYTICS"] = ""
os.environ["ENV"] = "test"
os.environ["SEED_ENABLED"] = "false"
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ["SECRET_KEY"] = "pytest-secret-key-not-for-production-use-32b"
os.environ["CORS_ORIGINS"] = "*"
