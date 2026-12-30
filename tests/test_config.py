import pytest
from pydantic import ValidationError

from collectivemind.config import Settings, WriteForbidden


def make(**kw):
    return Settings(_env_file=None, **kw)


def test_defaults_are_safe(monkeypatch):
    monkeypatch.delenv("LAB_MODE", raising=False)
    with pytest.raises(WriteForbidden, match="dry_run"):
        make(write_host_allowlist="erp.test").check_write("https://erp.test/api")


def test_lab_write_only_reaches_allowlisted_hosts():
    s = make(lab_mode="lab_write", write_host_allowlist="erp.test, mock.test")
    s.check_write("https://erp.test/api")
    for url in ("https://evil.test/", "https://erp.test.evil.test/", "https://erp.test@evil.test/", "erp.test"):
        with pytest.raises(WriteForbidden):
            s.check_write(url)


@pytest.mark.parametrize("bad", [{"lab_mode": "prod"}, {"llm_provider": "other"}, {"public_base_url": "http://x.test"}, {"public_base_url": "https://x.test/a"}])
def test_invalid_settings_rejected(bad):
    with pytest.raises(ValidationError):
        make(**bad)


def test_secret_not_in_repr():
    assert "s3cret" not in repr(make(twilio_auth_token="s3cret"))


@pytest.mark.parametrize("scheme", ["postgres", "postgresql"])
def test_host_provided_database_url_uses_psycopg3(scheme):
    s = make(database_url=f"{scheme}://u:pw@h/db")
    assert s.database_url.get_secret_value() == "postgresql+psycopg://u:pw@h/db"
    assert "pw" not in repr(s)
