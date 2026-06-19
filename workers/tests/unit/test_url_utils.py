"""Unit tests for :mod:`workers.shared.url_utils` (issue #377)."""

from __future__ import annotations

import pytest

from workers.shared.url_utils import is_valid_public_url


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        "https://www.dodf.df.gov.br/dodf/materia/12345",
        "http://www.in.gov.br/web/dou/-/portaria-123",
        "https://pt.wikipedia.org/wiki/Brasil",
        "https://www.jusbrasil.com.br/jurisprudencia/12345",
        "https://www.linkedin.com/in/maria-silva",
    ],
)
def test_accepts_real_public_urls(url):
    assert is_valid_public_url(url) is True


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        "",
        None,
        "not a url",
        "ftp://example.org/file",
        "javascript:alert(1)",
        "//no-scheme.example/x",
        "https://stub.invalid/?q=x",
        "https://foo.test/page",
        "https://service.example/x",
        "https://example.com/page",
        "https://docs.example.org/page",
        "http://localhost/page",
        "https://localhost",
    ],
)
def test_rejects_invalid_or_non_resolving_urls(url):
    assert is_valid_public_url(url) is False
