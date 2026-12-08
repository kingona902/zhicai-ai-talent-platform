# -*- coding: utf-8 -*-
"""当前模型基线。

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

import app.models  # noqa: F401
from app.models.base import metadata_obj

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    metadata_obj.create_all(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    metadata_obj.drop_all(op.get_bind())
