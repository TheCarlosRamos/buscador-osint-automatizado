"""Unit tests for the #109 notifications table.

Validates the SQLAlchemy model declaration for ``notifications``
(NOTIFICACAO in the modelling document). Pins that the column is named
``notification_type`` rather than ``type`` (deliberate rename to avoid
shadowing Python's ``type`` builtin).
"""

from __future__ import annotations

import pytest
from sqlalchemy import DateTime, ForeignKey, String, Text

from database.models import Notification


@pytest.mark.unit
class TestNotification:
    def test_table_name(self):
        assert Notification.__tablename__ == "notifications"

    def test_recipient_user_id_is_required_indexed_fk(self):
        col = Notification.__table__.columns["recipient_user_id"]
        assert col.nullable is False
        assert col.index is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "users" for c in col.foreign_keys)

    def test_notification_type_is_required_string_16_not_named_type(self):
        """``type`` shadows a Python builtin — column is deliberately renamed."""
        assert "type" not in Notification.__table__.columns
        col = Notification.__table__.columns["notification_type"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 16

    def test_subject_is_required_string_255(self):
        col = Notification.__table__.columns["subject"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 255

    def test_body_is_required_text(self):
        col = Notification.__table__.columns["body"]
        assert col.nullable is False
        assert isinstance(col.type, Text)

    def test_status_is_required_string_16(self):
        col = Notification.__table__.columns["status"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 16

    def test_sent_at_is_nullable_datetime(self):
        col = Notification.__table__.columns["sent_at"]
        assert col.nullable is True
        assert isinstance(col.type, DateTime)

    def test_error_is_nullable_text(self):
        col = Notification.__table__.columns["error"]
        assert col.nullable is True
        assert isinstance(col.type, Text)

    def test_created_at_is_required_datetime(self):
        col = Notification.__table__.columns["created_at"]
        assert col.nullable is False
        assert isinstance(col.type, DateTime)
