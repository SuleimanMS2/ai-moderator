import pytest

from app.config import Settings


@pytest.mark.parametrize(
    "url, expected",
    [
        ("postgres://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("postgresql://u:p@host/db?sslmode=require", "postgresql+psycopg://u:p@host/db?sslmode=require"),
        ("postgresql+psycopg://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("sqlite:///./moderator.db", "sqlite:///./moderator.db"),
    ],
)
def test_database_url_gets_psycopg_driver(url, expected):
    assert Settings(database_url=url).database_url == expected
