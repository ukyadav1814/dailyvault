"""Standalone MongoDB Atlas index bootstrap & reward pool initializer."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import get_settings
from backend.database import db_manager


async def main() -> None:
    cfg = get_settings()
    await db_manager.connect(cfg)
    print(f"Indexes and reward_pool initialized for database '{cfg.mongodb_db_name}'.")
    await db_manager.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
