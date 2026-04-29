"""Authentication module: login, refresh, logout, admin password reset.

Public surface is :data:`router` (FastAPI ``APIRouter``) — mounted by
:mod:`src.main`. Other modules are internal implementation details.

Issue #62. MFA was explicitly removed from project scope.
"""
