"""Unit tests for backend/scripts/upload_backup.py (issue #77).

Exercises the upload helper with a stub S3 client so the test stays in the
unit suite. End-to-end backup / restore is verified by the manual procedure
in documentation/database/BACKUP_RESTORE.md.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# The script lives in backend/scripts/, which is not a package. Add it so
# the module is importable for the test session.
_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import upload_backup  # noqa: E402


@pytest.fixture
def fake_backup_file(tmp_path):
    f = tmp_path / "osint_backup_2026-05-01T03-00-00Z.dump"
    f.write_bytes(b"fake-pg-dump-payload")
    return f


@pytest.mark.unit
class TestUpload:
    def test_uploads_to_correct_key(self, fake_backup_file):
        s3 = MagicMock()
        key = upload_backup.upload(fake_backup_file, bucket="osint-backups", prefix="db/", s3_client=s3)

        assert key == "db/osint_backup_2026-05-01T03-00-00Z.dump"
        s3.upload_file.assert_called_once_with(
            str(fake_backup_file), "osint-backups", "db/osint_backup_2026-05-01T03-00-00Z.dump"
        )

    def test_strips_trailing_slash_from_prefix(self, fake_backup_file):
        s3 = MagicMock()
        key = upload_backup.upload(fake_backup_file, bucket="b", prefix="db///", s3_client=s3)
        assert key == "db/osint_backup_2026-05-01T03-00-00Z.dump"

    def test_create_bucket_already_exists_is_swallowed(self, fake_backup_file):
        s3 = MagicMock()
        s3.create_bucket.side_effect = RuntimeError("BucketAlreadyOwnedByYou: ...")

        # Should NOT raise — already-exists is the expected steady-state.
        key = upload_backup.upload(fake_backup_file, bucket="b", prefix="db/", s3_client=s3)
        assert key == "db/osint_backup_2026-05-01T03-00-00Z.dump"
        s3.upload_file.assert_called_once()

    def test_create_bucket_unknown_error_propagates(self, fake_backup_file):
        s3 = MagicMock()
        s3.create_bucket.side_effect = RuntimeError("InternalError: seaweedfs is on fire")

        with pytest.raises(RuntimeError, match="on fire"):
            upload_backup.upload(fake_backup_file, bucket="b", prefix="db/", s3_client=s3)

        s3.upload_file.assert_not_called()

    def test_missing_file_raises(self, tmp_path):
        missing = tmp_path / "nope.sql.gz"
        with pytest.raises(FileNotFoundError):
            upload_backup.upload(missing, bucket="b", prefix="db/", s3_client=MagicMock())


@pytest.mark.unit
class TestMainExitCodes:
    def test_exit_1_when_file_missing(self, tmp_path, monkeypatch):
        missing = tmp_path / "absent.sql.gz"
        # No s3_client override path through main(); patch the import so it
        # never tries to talk to a real S3.
        monkeypatch.setattr(upload_backup, "upload", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError(missing)))
        rc = upload_backup.main(["--file", str(missing), "--bucket", "b"])
        assert rc == 1

    def test_exit_1_when_upload_raises(self, fake_backup_file, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("network unreachable")

        monkeypatch.setattr(upload_backup, "upload", boom)
        rc = upload_backup.main(["--file", str(fake_backup_file), "--bucket", "b"])
        assert rc == 1

    def test_exit_0_on_success(self, fake_backup_file, monkeypatch):
        monkeypatch.setattr(upload_backup, "upload", lambda *a, **k: "db/x.sql.gz")
        rc = upload_backup.main(["--file", str(fake_backup_file), "--bucket", "b"])
        assert rc == 0
