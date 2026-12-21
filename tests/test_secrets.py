import pytest

from bsm import secrets


def test_logins_come_from_numbered_slots_and_hide_email_and_password(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comment\n"
                   "BSM_LOGIN_01_NAME=xXAngelXx\nBSM_LOGIN_01_USER=angel@test\nBSM_LOGIN_01_PASSWORD=\"p=w\"\n"
                   "BSM_LOGIN_02_NAME=Half\nBSM_LOGIN_02_USER=half@test\nBSM_LOGIN_02_PASSWORD=\n"
                   "BSM_LOGIN_03_NAME=\nBSM_LOGIN_03_USER=\nBSM_LOGIN_03_PASSWORD=\n", encoding="utf-8")
    assert secrets.names(env) == ["xXAngelXx"]
    got = secrets.login("xxangelxx", env)
    assert (got.slot, got.user, got.password) == ("01", "angel@test", "p=w")
    assert "angel@test" not in repr(got) and "p=w" not in repr(got)
    with pytest.raises(KeyError):
        secrets.login("Half", env)
