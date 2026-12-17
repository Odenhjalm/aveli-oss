from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jose import JWTError, jwt

from app import auth
from app import db as app_db
from app.utils import supabase_jwt
from app.utils.supabase_jwt import SupabaseJwtError


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes(32, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _ec_signing_key(*, kid: str) -> tuple[str, dict[str, object]]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_numbers = private_key.public_key().public_numbers()
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    return private_pem, {
        "alg": "ES256",
        "crv": "P-256",
        "key_ops": ["verify"],
        "kid": kid,
        "kty": "EC",
        "use": "sig",
        "x": _b64url_uint(public_numbers.x),
        "y": _b64url_uint(public_numbers.y),
    }


def _es256_token(
    *,
    private_pem: str,
    kid: str,
    issuer: str,
    sub: str,
    audience: str = "authenticated",
) -> str:
    return jwt.encode(
        {
            "sub": sub,
            "email": f"{sub}@example.com",
            "role": "authenticated",
            "aud": audience,
            "iss": issuer,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        private_pem,
        algorithm="ES256",
        headers={"kid": kid, "alg": "ES256"},
    )


def _configure_supabase_jwks(monkeypatch, *, kid: str = "test-kid"):
    issuer = "https://sample-bde39a.example.invalid/auth/v1"
    jwks_url = "https://sample-bde39a.example.invalid/auth/v1/.well-known/jwks.json"
    private_pem, key = _ec_signing_key(kid=kid)
    supabase_jwt._JWKS_CACHE.update({"url": None, "expires_at": 0.0, "keys": {}})
    monkeypatch.setattr(auth.settings, "jwt_secret", "local-secret", raising=False)
    monkeypatch.setattr(auth.settings, "jwt_algorithm", "HS256", raising=False)
    monkeypatch.setattr(auth.settings, "supabase_url", None, raising=False)
    monkeypatch.setattr(auth.settings, "supabase_jwks_url", jwks_url, raising=False)
    monkeypatch.setattr(auth.settings, "supabase_jwt_issuer", issuer, raising=False)
    monkeypatch.setattr(
        supabase_jwt,
        "_fetch_jwks",
        lambda url: {"keys": [key]},
        raising=False,
    )
    return private_pem, issuer, kid


async def _insert_auth_user(user_id: str, email: str) -> None:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO auth.users (
                    id,
                    email,
                    encrypted_password,
                    created_at,
                    updated_at
                )
                VALUES (%s::uuid, %s, %s, now(), now())
                ON CONFLICT (id) DO UPDATE
                  SET email = excluded.email,
                      updated_at = now()
                """,
                (user_id, email, "supabase-auth-managed-test-placeholder"),
            )
            await conn.commit()


async def _delete_auth_subject(user_id: str) -> None:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "DELETE FROM app.auth_subjects WHERE user_id = %s::uuid",
                (user_id,),
            )
            await conn.commit()


async def _fetch_auth_subject(user_id: str) -> dict[str, str] | None:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT user_id::text,
                       email,
                       onboarding_state,
                       role::text
                FROM app.auth_subjects
                WHERE user_id = %s::uuid
                LIMIT 1
                """,
                (user_id,),
            )
            row = await cur.fetchone()
    if row is None:
        return None
    return {
        "user_id": row[0],
        "email": row[1],
        "onboarding_state": row[2],
        "role": row[3],
    }


def test_supabase_jwt_verification_config_preserves_production_defaults(monkeypatch):
    monkeypatch.setattr(auth.settings, "supabase_url", None, raising=False)
    monkeypatch.setattr(auth.settings, "supabase_jwks_url", None, raising=False)
    monkeypatch.setattr(auth.settings, "supabase_jwt_issuer", None, raising=False)

    config = auth.supabase_jwt_verification_config()

    assert (
        config.issuer
        == "https://sample-545483.example.invalid/auth/v1"
    )
    assert (
        config.jwks_url
        == "https://sample-545483.example.invalid/auth/v1/.well-known/jwks.json"
    )
    assert config.audience == "authenticated"


def test_supabase_jwt_verification_config_derives_from_supabase_url(monkeypatch):
    monkeypatch.setattr(
        auth.settings,
        "supabase_url",
        "https://sample-2079fa.example.invalid",
        raising=False,
    )
    monkeypatch.setattr(auth.settings, "supabase_jwks_url", None, raising=False)
    monkeypatch.setattr(auth.settings, "supabase_jwt_issuer", None, raising=False)

    config = auth.supabase_jwt_verification_config()

    assert config.issuer == "https://sample-2079fa.example.invalid/auth/v1"
    assert (
        config.jwks_url
        == "https://sample-2079fa.example.invalid/auth/v1/.well-known/jwks.json"
    )


def test_supabase_jwt_verification_config_accepts_matching_nonprod_env(
    monkeypatch,
):
    monkeypatch.setattr(
        auth.settings,
        "supabase_url",
        "https://sample-66642e.example.invalid",
        raising=False,
    )
    monkeypatch.setattr(
        auth.settings,
        "supabase_jwt_issuer",
        "https://sample-66642e.example.invalid/auth/v1",
        raising=False,
    )
    monkeypatch.setattr(
        auth.settings,
        "supabase_jwks_url",
        "https://sample-66642e.example.invalid/auth/v1/.well-known/jwks.json",
        raising=False,
    )

    config = auth.supabase_jwt_verification_config()

    assert config.issuer == "https://sample-66642e.example.invalid/auth/v1"
    assert (
        config.jwks_url
        == "https://sample-66642e.example.invalid/auth/v1/.well-known/jwks.json"
    )


def test_supabase_jwt_verification_config_rejects_mismatched_issuer(
    monkeypatch,
):
    monkeypatch.setattr(
        auth.settings,
        "supabase_url",
        "https://sample-66642e.example.invalid",
        raising=False,
    )
    monkeypatch.setattr(
        auth.settings,
        "supabase_jwt_issuer",
        "https://sample-37762b.example.invalid/auth/v1",
        raising=False,
    )
    monkeypatch.setattr(auth.settings, "supabase_jwks_url", None, raising=False)

    with pytest.raises(SupabaseJwtError):
        auth.supabase_jwt_verification_config()


def test_supabase_jwt_verification_config_rejects_mismatched_jwks(
    monkeypatch,
):
    monkeypatch.setattr(auth.settings, "supabase_url", None, raising=False)
    monkeypatch.setattr(
        auth.settings,
        "supabase_jwt_issuer",
        "https://sample-66642e.example.invalid/auth/v1",
        raising=False,
    )
    monkeypatch.setattr(
        auth.settings,
        "supabase_jwks_url",
        "https://sample-37762b.example.invalid/auth/v1/.well-known/jwks.json",
        raising=False,
    )

    with pytest.raises(SupabaseJwtError):
        auth.supabase_jwt_verification_config()


def test_supabase_jwt_verification_config_rejects_non_supabase_issuer(
    monkeypatch,
):
    monkeypatch.setattr(auth.settings, "supabase_url", None, raising=False)
    monkeypatch.setattr(
        auth.settings,
        "supabase_jwt_issuer",
        "https://issuer.example.com/auth/v1",
        raising=False,
    )
    monkeypatch.setattr(auth.settings, "supabase_jwks_url", None, raising=False)

    with pytest.raises(SupabaseJwtError):
        auth.supabase_jwt_verification_config()


def test_supabase_jwt_verification_config_derives_issuer_from_jwks_url(
    monkeypatch,
):
    monkeypatch.setattr(auth.settings, "supabase_url", None, raising=False)
    monkeypatch.setattr(auth.settings, "supabase_jwt_issuer", None, raising=False)
    monkeypatch.setattr(
        auth.settings,
        "supabase_jwks_url",
        "https://sample-8844ae.example.invalid/auth/v1/.well-known/jwks.json",
        raising=False,
    )

    config = auth.supabase_jwt_verification_config()

    assert config.issuer == "https://sample-8844ae.example.invalid/auth/v1"
    assert (
        config.jwks_url
        == "https://sample-8844ae.example.invalid/auth/v1/.well-known/jwks.json"
    )


def test_decode_access_token_accepts_supabase_es256_jwks_token(monkeypatch):
    private_pem, issuer, kid = _configure_supabase_jwks(monkeypatch)

    payload, source = auth._decode_access_token(
        _es256_token(
            private_pem=private_pem,
            kid=kid,
            issuer=issuer,
            sub="11111111-1111-4111-8111-111111111111",
        )
    )

    assert source == "supabase"
    assert payload["sub"] == "11111111-1111-4111-8111-111111111111"


def test_decode_access_token_rejects_supabase_token_with_unknown_kid(monkeypatch):
    private_pem, issuer, _ = _configure_supabase_jwks(monkeypatch, kid="known-kid")

    with pytest.raises(JWTError):
        auth._decode_access_token(
            _es256_token(
                private_pem=private_pem,
                kid="unknown-kid",
                issuer=issuer,
                sub="22222222-2222-4222-8222-222222222222",
            )
        )


def test_decode_access_token_enforces_supabase_audience(monkeypatch):
    private_pem, issuer, kid = _configure_supabase_jwks(monkeypatch)

    with pytest.raises(JWTError):
        auth._decode_access_token(
            _es256_token(
                private_pem=private_pem,
                kid=kid,
                issuer=issuer,
                audience="wrong-audience",
                sub="22222222-2222-4222-8222-222222222222",
            )
        )


def test_decode_access_token_rejects_supabase_hs256_tokens(monkeypatch):
    monkeypatch.setattr(auth.settings, "jwt_secret", "local-secret", raising=False)
    monkeypatch.setattr(auth.settings, "jwt_algorithm", "HS256", raising=False)

    with pytest.raises(JWTError):
        auth._decode_access_token(
            jwt.encode(
                {
                    "sub": "22222222-2222-4222-8222-222222222222",
                    "email": "user@example.com",
                    "role": "authenticated",
                    "aud": "authenticated",
                    "iss": "https://sample-bde39a.example.invalid/auth/v1",
                    "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
                },
                "supabase-secret",
                algorithm="HS256",
            )
        )


def test_decode_access_token_rejects_wrong_supabase_issuer(monkeypatch):
    private_pem, issuer, kid = _configure_supabase_jwks(monkeypatch)

    with pytest.raises(JWTError):
        auth._decode_access_token(
            _es256_token(
                private_pem=private_pem,
                kid=kid,
                issuer=f"{issuer}/wrong",
                sub="22222222-2222-4222-8222-222222222222",
            )
        )


def test_decode_access_token_rejects_invalid_jwks(monkeypatch):
    private_pem, issuer, kid = _configure_supabase_jwks(monkeypatch)
    monkeypatch.setattr(
        supabase_jwt,
        "_fetch_jwks",
        lambda url: {"not_keys": []},
        raising=False,
    )
    supabase_jwt._JWKS_CACHE.update({"url": None, "expires_at": 0.0, "keys": {}})

    with pytest.raises(JWTError):
        auth._decode_access_token(
            _es256_token(
                private_pem=private_pem,
                kid=kid,
                issuer=issuer,
                sub="22222222-2222-4222-8222-222222222222",
            )
        )


def test_decode_access_token_prefers_local_jwt_secret_for_local_tokens(monkeypatch):
    monkeypatch.setattr(auth.settings, "jwt_secret", "local-secret", raising=False)
    monkeypatch.setattr(auth.settings, "jwt_algorithm", "HS256", raising=False)

    token = jwt.encode(
        {
            "sub": "33333333-3333-4333-8333-333333333333",
            "token_type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        "local-secret",
        algorithm="HS256",
    )

    payload, source = auth._decode_access_token(token)

    assert source == "local"
    assert payload["sub"] == "33333333-3333-4333-8333-333333333333"


async def test_entry_state_with_supabase_jwt_ensures_missing_auth_subject(
    async_client,
    monkeypatch,
):
    private_pem, issuer, kid = _configure_supabase_jwks(monkeypatch)
    user_id = "44444444-4444-4444-8444-444444444444"
    email = "jwt-projection@example.com"
    await _insert_auth_user(user_id, email)
    await _delete_auth_subject(user_id)

    token = _es256_token(
        private_pem=private_pem,
        kid=kid,
        issuer=issuer,
        sub=user_id,
    )
    response = await async_client.get(
        "/entry-state",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert {
        key: body[key]
        for key in (
            "can_enter_app",
            "onboarding_state",
            "onboarding_completed",
            "membership_active",
            "needs_onboarding",
            "needs_payment",
            "role",
        )
    } == {
        "can_enter_app": False,
        "onboarding_state": "incomplete",
        "onboarding_completed": False,
        "membership_active": False,
        "needs_onboarding": True,
        "needs_payment": True,
        "role": "learner",
    }
    assert await _fetch_auth_subject(user_id) == {
        "user_id": user_id,
        "email": email,
        "onboarding_state": "incomplete",
        "role": "learner",
    }
