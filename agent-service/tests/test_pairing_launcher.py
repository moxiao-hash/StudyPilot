"""Default launcher pairing console; no terminal GUI, provider key, or listener in tests."""
import io
from types import SimpleNamespace
from unittest.mock import Mock

from tests.test_official_launcher import launcher, config, deps, argv


def test_pairing_console_requires_explicit_matching_approval(launcher):
    manager = SimpleNamespace(approve=Mock(return_value=True), reject=Mock(return_value=True), revoke_all=Mock())
    server = SimpleNamespace(should_exit=False)
    output = io.StringIO()
    launcher.pairing_console(manager, server, io.StringIO('approve ABCD-1234\nreject EFGH-5678\ninvalid synthetic-secret\nquit\n'), output)
    manager.approve.assert_called_once_with('ABCD-1234')
    manager.reject.assert_called_once_with('EFGH-5678')
    assert 'synthetic-secret' not in output.getvalue()
    assert server.should_exit is True
    manager.revoke_all.assert_called_once()


def test_console_eof_revokes_without_approving(launcher):
    manager = SimpleNamespace(approve=Mock(), reject=Mock(), revoke_all=Mock())
    server = SimpleNamespace(should_exit=False)
    launcher.pairing_console(manager, server, io.StringIO(''), io.StringIO())
    manager.approve.assert_not_called()
    manager.revoke_all.assert_called_once()
    assert server.should_exit


def test_notice_prints_only_nonsecret_confirmation_facts(launcher):
    output = io.StringIO()
    launcher.print_pairing_notice({'compareCode': 'ABCD-1234', 'origin': 'http://localhost:5173', 'host': '127.0.0.1:18100', 'owner': 'dev-owner', 'expiresAt': 123, 'token': 'synthetic-secret', 'nonce': 'synthetic-nonce'}, output)
    assert 'ABCD-1234' in output.getvalue()
    assert 'http://localhost:5173' in output.getvalue()
    assert 'synthetic' not in output.getvalue()


def test_console_never_echoes_arbitrary_input_or_secret(launcher):
    manager = SimpleNamespace(approve=Mock(return_value=False), reject=Mock(return_value=False), revoke_all=Mock())
    server = SimpleNamespace(should_exit=False)
    output = io.StringIO()
    launcher.pairing_console(
        manager, server,
        io.StringIO("approve sk-accidental-paste-1234567890\nreject pasted-secret-token-xyz\nsuper-secret-garbage-paste\nquit\n"),
        output,
    )
    text = output.getvalue()
    assert "sk-accidental-paste" not in text
    assert "pasted-secret" not in text
    assert "super-secret" not in text
    assert "Pairing approval failed or code expired." in text
    assert "Pairing rejection failed or code expired." in text


def test_console_quit_and_eof_invokes_shutdown_fn(launcher):
    manager = SimpleNamespace(approve=Mock(), reject=Mock(), revoke_all=Mock())
    server = SimpleNamespace(should_exit=False)
    shutdown_mock = Mock()
    launcher.pairing_console(manager, server, io.StringIO("quit\n"), io.StringIO(), shutdown_fn=shutdown_mock)
    shutdown_mock.assert_called_once()

    shutdown_mock_eof = Mock()
    server2 = SimpleNamespace(should_exit=False)
    launcher.pairing_console(manager, server2, io.StringIO(""), io.StringIO(), shutdown_fn=shutdown_mock_eof)
    shutdown_mock_eof.assert_called_once()


def test_default_launch_pairs_without_getpass_or_static_bearer(launcher, config, deps, monkeypatch):
    from unittest.mock import patch
    with patch.dict('os.environ'):
        assert launcher.main(argv(config)) == 0
    deps.prompt.assert_not_called()
    kwargs = deps.create.call_args.kwargs
    assert kwargs['pairing_enabled'] is True
    assert 'access_token' not in kwargs['official_trial']
    assert kwargs['official_only'] is True
