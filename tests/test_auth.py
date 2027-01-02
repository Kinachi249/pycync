import time
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import ClientConnectionError

from pycync import User
from pycync.auth import Auth
from pycync.exceptions import AuthFailedError, CyncError, RefreshFailedError


def _response(status, payload=None):
    """An aiohttp-like response usable as an async context manager."""
    resp = MagicMock()
    resp.status = status
    resp.json = AsyncMock(return_value=payload if payload is not None else {})
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    return resp


def _auth(resp=None, request_side_effect=None):
    session = MagicMock()
    if request_side_effect is not None:
        session.request = AsyncMock(side_effect=request_side_effect)
    else:
        session.request = AsyncMock(return_value=resp)
    user = User("a", "r", "z", 1, expires_at=(time.time() * 1000) + 3600000)
    return Auth(session, user=user)


@pytest.mark.asyncio
async def test_refresh_success_sets_new_token():
    auth = _auth(
        _response(
            200,
            {"access_token": "new_a", "refresh_token": "new_r", "expire_in": 3600},
        )
    )
    await auth.async_refresh_user_token()
    assert auth.user.access_token == "new_a"
    assert auth.user.refresh_token == "new_r"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403])
async def test_refresh_rejection_raises_auth_failed(status):
    auth = _auth(_response(status))
    with pytest.raises(AuthFailedError):
        await auth.async_refresh_user_token()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 502, 503])
async def test_refresh_server_error_raises_refresh_failed(status):
    auth = _auth(_response(status))
    with pytest.raises(RefreshFailedError):
        await auth.async_refresh_user_token()


@pytest.mark.asyncio
async def test_refresh_network_error_raises_refresh_failed():
    auth = _auth(request_side_effect=ClientConnectionError("boom"))
    with pytest.raises(RefreshFailedError):
        await auth.async_refresh_user_token()


@pytest.mark.asyncio
async def test_refresh_timeout_raises_refresh_failed():
    auth = _auth(request_side_effect=TimeoutError())
    with pytest.raises(RefreshFailedError):
        await auth.async_refresh_user_token()


@pytest.mark.asyncio
async def test_refresh_malformed_body_raises_refresh_failed():
    auth = _auth(_response(200, {"access_token": "only_access"}))
    with pytest.raises(RefreshFailedError):
        await auth.async_refresh_user_token()


def test_refresh_failed_error_is_a_cync_error():
    assert issubclass(RefreshFailedError, CyncError)
    assert not issubclass(RefreshFailedError, AuthFailedError)
