from secrets import token_hex

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings


def test_compose_database_url_keeps_literal_password_out_of_display():
    credential = token_hex(16) + "@/:%"
    settings = Settings(
        _env_file=None,
        DATABASE_URL=None,
        DB_HOST="postgres",
        DB_USER="grocery",
        DB_NAME="grocery_db",
        POSTGRES_PASSWORD=SecretStr(credential),
    )

    assert settings.database_url.host == "postgres"
    assert settings.database_url.database == "grocery_db"
    assert settings.database_url.password == credential
    assert credential not in str(settings.database_url)
    assert credential not in repr(settings)


def test_database_url_override_takes_precedence():
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://tester@127.0.0.1:55432/isolated_test",
        DB_HOST="postgres",
    )
    assert settings.database_url.port == 55432
    assert settings.database_url.database == "isolated_test"


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.com:11434",
        "ftp://localhost",
        "http://localhost/api",
        "http://user:example@localhost",
        "http://172.23.112.1?other=1",
        "http://0.0.0.0",
    ],
)
def test_ollama_rejects_origins_outside_local_provider_contract(origin):
    with pytest.raises(ValidationError, match="trusted local origin"):
        Settings(_env_file=None, OLLAMA_URL=origin)


@pytest.mark.parametrize(
    "origin",
    [
        "http://172.23.112.1:11434",
        "http://localhost:11434",
        "http://host.docker.internal:11434",
        "http://[::1]:11434",
    ],
)
def test_ollama_accepts_an_explicit_trusted_host(origin):
    configuration = Settings(_env_file=None, OLLAMA_URL=origin)
    assert configuration.OLLAMA_MODEL == "qwen3:4b-instruct"
    assert configuration.LLM_CLOUD_FALLBACK is False


def test_production_demands_https_and_a_stable_secret():
    with pytest.raises(ValidationError, match="Production requires HTTPS"):
        Settings(_env_file=None, ENV_MODE="production")
    configuration = Settings(
        _env_file=None,
        ENV_MODE="production",
        SESSION_SIGNING_KEY=token_hex(32),
        FRONTEND_URL="https://grocery.example",
        GOOGLE_REDIRECT_URI="https://grocery.example/callback",
        ALLOWED_ORIGINS="https://grocery.example",
    )
    assert configuration.secure_cookies


def test_cleartext_cloud_endpoints_are_rejected():
    with pytest.raises(ValidationError, match="HTTPS provider"):
        Settings(
            _env_file=None,
            LLM_PROVIDERS='[{"model":"example","base_url":"http://localhost"}]',
        )
