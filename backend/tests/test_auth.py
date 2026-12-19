from fastapi import HTTPException, Response

from auth import USER_ID_COOKIE_NAME, current_user_id


def test_header_user_id_is_persisted_in_cookie():
    response = Response()

    user_id = current_user_id(response, x_facadegpt_user_id="local:test-user", facadegpt_user_id=None)

    assert user_id == "local:test-user"
    cookie = response.headers["set-cookie"]
    assert f"{USER_ID_COOKIE_NAME}=local:test-user" in cookie
    assert "Max-Age=31536000" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie


def test_existing_cookie_wins_when_local_storage_header_changes():
    response = Response()

    user_id = current_user_id(
        response,
        x_facadegpt_user_id="local:new-random-id",
        facadegpt_user_id="local:stable-cookie-id",
    )

    assert user_id == "local:stable-cookie-id"


def test_missing_identity_gets_new_private_user_id():
    response = Response()

    user_id = current_user_id(response, x_facadegpt_user_id=None, facadegpt_user_id=None)

    assert user_id.startswith("local:")
    assert user_id != "local-anonymous-user"


def test_invalid_header_is_rejected_even_when_cookie_exists():
    response = Response()

    try:
        current_user_id(response, x_facadegpt_user_id="bad user id", facadegpt_user_id="local:stable-cookie-id")
    except HTTPException as error:
        assert error.status_code == 400
    else:
        raise AssertionError("Invalid user id was accepted")
