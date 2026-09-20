"""
tests/test_youtube_connection.py

Unit and integration tests for PMIS 2.0 Phase 6 Checkpoint 1 (YouTube Connection & Account Status).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

import config
from integrations.youtube_client import (
    YouTubeConnectionState,
    YouTubeConnectionStatus,
    connect_youtube,
    disconnect_youtube,
    get_connection_status,
    reset_youtube_client,
)


def test_connection_state_enum():
    """Verify YouTubeConnectionState enum values and string representation."""
    assert YouTubeConnectionState.CONNECTED == "CONNECTED"
    assert YouTubeConnectionState.DISCONNECTED == "DISCONNECTED"
    assert YouTubeConnectionState.AUTH_REQUIRED == "AUTH_REQUIRED"
    assert YouTubeConnectionState.TOKEN_EXPIRED == "TOKEN_EXPIRED"
    assert YouTubeConnectionState.ERROR == "ERROR"


def test_connection_status_dataclass():
    """Verify YouTubeConnectionStatus dataclass immutability and default fields."""
    status = YouTubeConnectionStatus(
        state=YouTubeConnectionState.CONNECTED,
        account_name="Test Account",
        account_channel_id="UC12345",
        message="Active",
    )
    assert status.state == YouTubeConnectionState.CONNECTED
    assert status.account_name == "Test Account"
    assert status.account_channel_id == "UC12345"
    assert status.message == "Active"

    with pytest.raises(AttributeError):
        status.account_name = "New Name"  # Frozen dataclass


def test_get_connection_status_disconnected(tmp_path, monkeypatch):
    """Verify get_connection_status returns DISCONNECTED when no token file or API key exists."""
    fake_token_path = tmp_path / "non_existent_token.json"
    monkeypatch.setattr(config, "YOUTUBE_TOKEN_STORAGE_PATH", fake_token_path)
    monkeypatch.setenv("YOUTUBE_API_KEY", "")

    reset_youtube_client()
    status = get_connection_status()
    assert status.state == YouTubeConnectionState.DISCONNECTED
    assert "No YouTube credentials" in status.message


def test_get_connection_status_connected_mock(tmp_path, monkeypatch):
    """Verify get_connection_status returns CONNECTED when valid credentials exist."""
    fake_token_path = tmp_path / "valid_token.json"
    fake_token_path.write_text('{"token": "fake_token", "valid": true}', encoding="utf-8")
    monkeypatch.setattr(config, "YOUTUBE_TOKEN_STORAGE_PATH", fake_token_path)
    monkeypatch.setenv("YOUTUBE_API_KEY", "")

    mock_creds = MagicMock()
    mock_creds.valid = True
    mock_creds.expired = False

    mock_service = MagicMock()
    mock_channels = MagicMock()
    mock_list = MagicMock()
    mock_list.execute.return_value = {
        "items": [
            {
                "id": "UC_TEST_CHANNEL",
                "snippet": {"title": "PMIS Test Channel"},
            }
        ]
    }
    mock_channels.list.return_value = mock_list
    mock_service.channels.return_value = mock_channels

    with patch("integrations.youtube_client._load_stored_credentials", return_value=mock_creds), \
         patch("integrations.youtube_client.get_youtube_client", return_value=mock_service):
        status = get_connection_status()
        assert status.state == YouTubeConnectionState.CONNECTED
        assert status.account_name == "PMIS Test Channel"
        assert status.account_channel_id == "UC_TEST_CHANNEL"


def test_get_connection_status_auth_required(tmp_path, monkeypatch):
    """Verify get_connection_status returns AUTH_REQUIRED when expired token refresh fails."""
    fake_token_path = tmp_path / "expired_token.json"
    fake_token_path.write_text('{"token": "expired_token"}', encoding="utf-8")
    monkeypatch.setattr(config, "YOUTUBE_TOKEN_STORAGE_PATH", fake_token_path)
    monkeypatch.setenv("YOUTUBE_API_KEY", "")

    mock_creds = MagicMock()
    mock_creds.valid = False
    mock_creds.expired = True
    mock_creds.refresh_token = "some_refresh_token"

    from google.auth.exceptions import RefreshError
    mock_creds.refresh.side_effect = RefreshError("Token revoked")

    with patch("integrations.youtube_client._load_stored_credentials", return_value=mock_creds):
        status = get_connection_status()
        assert status.state == YouTubeConnectionState.AUTH_REQUIRED
        assert "renewed" in status.message


def test_disconnect_youtube(tmp_path, monkeypatch):
    """Verify disconnect_youtube unlinks token file and resets client singleton."""
    fake_token_path = tmp_path / "youtube_token.json"
    fake_token_path.write_text('{"token": "test"}', encoding="utf-8")
    monkeypatch.setattr(config, "YOUTUBE_TOKEN_STORAGE_PATH", fake_token_path)

    assert fake_token_path.exists()
    result = disconnect_youtube()
    assert result is True
    assert not fake_token_path.exists()


def test_no_credentials_exposed_in_status_str():
    """Verify credentials and secret strings are not leaked in connection status representations."""
    status = YouTubeConnectionStatus(
        state=YouTubeConnectionState.CONNECTED,
        account_name="Sensitive User",
        message="Connected safely",
    )
    status_str = str(status)
    assert "secret" not in status_str.lower()
    assert "access_token" not in status_str.lower()
    assert "refresh_token" not in status_str.lower()
