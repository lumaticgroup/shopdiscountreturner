import pytest
from web_admin import app, verify_admin_auth
import config


def test_admin_routes_exist():
    route_paths = [route.path for route in app.routes]
    assert '/' in route_paths
    assert '/admin' in route_paths
    assert '/admin.html' in route_paths
    assert '/templates/admin.html' in route_paths
    assert '/api/users' in route_paths
    assert '/api/users/{chat_id}/grant' in route_paths
    assert '/api/users/{chat_id}/revoke' in route_paths
    assert '/api/users/{chat_id}/reset_trial' in route_paths


def test_verify_admin_auth_success(monkeypatch):
    monkeypatch.setattr(config, 'ADMIN_PASSWORD', 'Secret123')
    # Header auth
    assert verify_admin_auth(x_admin_password='Secret123', password=None) is True
    # Query auth
    assert verify_admin_auth(x_admin_password=None, password='Secret123') is True


def test_verify_admin_auth_failure(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(config, 'ADMIN_PASSWORD', 'Secret123')

    with pytest.raises(HTTPException) as exc_info:
        verify_admin_auth(x_admin_password='WrongPassword', password=None)
    assert exc_info.value.status_code == 401

    with pytest.raises(HTTPException) as exc_info:
        verify_admin_auth(x_admin_password=None, password=None)
    assert exc_info.value.status_code == 401


def test_verify_admin_auth_empty_config(monkeypatch):
    monkeypatch.setattr(config, 'ADMIN_PASSWORD', '')
    # Should allow open access when password is empty
    assert verify_admin_auth(x_admin_password=None, password=None) is True
