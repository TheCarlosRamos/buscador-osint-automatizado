"""Unit tests for storage.bootstrap.ensure_buckets."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from storage import bootstrap
from storage.bootstrap import ensure_buckets


@pytest.mark.unit
class TestEnsureBuckets:
    def test_creates_missing_buckets(self):
        s3 = MagicMock()
        s3.head_bucket.side_effect = [
            Exception("404 Not Found"),
            Exception("404 Not Found"),
        ]
        result = ensure_buckets(s3=s3)
        assert result == ["bucket-evidencias-pcdf", "osint-exports"]
        assert s3.create_bucket.call_count == 2

    def test_skips_existing_buckets(self):
        s3 = MagicMock()
        result = ensure_buckets(s3=s3)
        assert result == ["bucket-evidencias-pcdf", "osint-exports"]
        s3.create_bucket.assert_not_called()

    def test_swallows_already_exists_on_create(self):
        s3 = MagicMock()
        s3.head_bucket.side_effect = Exception("404")
        s3.create_bucket.side_effect = Exception("BucketAlreadyOwnedByYou: ...")
        ensure_buckets(s3=s3)
        assert s3.create_bucket.call_count == 2

    def test_retries_transient_connection_refused(self, monkeypatch):
        s3 = MagicMock()
        s3.head_bucket.side_effect = [
            Exception("Connection refused"),
            None,
            None,
        ]
        sleep = MagicMock()
        monkeypatch.setattr(bootstrap.time, "sleep", sleep)

        result = ensure_buckets(s3=s3)

        assert result == ["bucket-evidencias-pcdf", "osint-exports"]
        sleep.assert_called_once_with(2.0)
