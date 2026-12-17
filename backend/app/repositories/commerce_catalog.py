from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Mapping

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import get_conn, pool


CommerceProductRow = dict[str, Any]
CommerceProviderProductMappingRow = dict[str, Any]
AppleStoreKitProductMatrixRow = dict[str, Any]
AppleStoreKitMappingPlannerRow = dict[str, Any]
AppleStoreKitMappingApplyResult = dict[str, list[CommerceProviderProductMappingRow]]


@dataclass(frozen=True)
class ProviderProductIdentity:
    provider: str
    provider_environment: str
    provider_product_id: str
    provider_price_id: str | None = None
    platform: str | None = None


_PRODUCT_SELECT = """
    SELECT product_key,
           product_type,
           target_kind,
           target_id,
           membership_interval,
           version_hash,
           active,
           sellable,
           metadata,
           created_at,
           updated_at
      FROM app.commerce_products
"""

_PROVIDER_MAPPING_SELECT = """
    SELECT id,
           product_key,
           provider,
           provider_environment,
           platform,
           provider_product_id,
           provider_price_id,
           store_product_type,
           amount_cents,
           currency,
           version_hash,
           active,
           sellable,
           metadata,
           created_at,
           updated_at
      FROM app.commerce_provider_product_mappings
"""

_PROVIDER_MAPPING_RETURNING = """
    RETURNING id,
              product_key,
              provider,
              provider_environment,
              platform,
              provider_product_id,
              provider_price_id,
              store_product_type,
              amount_cents,
              currency,
              version_hash,
              active,
              sellable,
              metadata,
              created_at,
              updated_at
"""

_APPLE_STOREKIT_PRODUCT_TYPES = (
    "membership_subscription",
    "course_purchase",
    "special_offer_purchase",
    "bundle_purchase",
)


def _normalize_required_text(value: Any, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} is required")
    return normalized


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _normalize_product(row: Mapping[str, Any] | None) -> CommerceProductRow | None:
    if row is None:
        return None
    return dict(row)


def _normalize_mapping(
    row: Mapping[str, Any] | None,
) -> CommerceProviderProductMappingRow | None:
    if row is None:
        return None
    return dict(row)


async def get_product_by_key(
    product_key: str,
    *,
    active_only: bool = True,
    conn: Any | None = None,
) -> CommerceProductRow | None:
    normalized_key = _normalize_required_text(product_key, "product_key")
    clauses = ["product_key = %s"]
    params: list[Any] = [normalized_key]
    if active_only:
        clauses.append("active is true")

    query = f"""
        {_PRODUCT_SELECT}
         WHERE {' AND '.join(clauses)}
         LIMIT 1
    """

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            return _normalize_product(await cur.fetchone())

    async with get_conn() as cur:
        await cur.execute(query, params)
        return _normalize_product(await cur.fetchone())


async def list_provider_mappings_for_product_key(
    product_key: str,
    *,
    provider: str | None = None,
    provider_environment: str | None = None,
    platform: str | None = None,
    active_only: bool = True,
    conn: Any | None = None,
) -> list[CommerceProviderProductMappingRow]:
    normalized_key = _normalize_required_text(product_key, "product_key")
    clauses = ["product_key = %s"]
    params: list[Any] = [normalized_key]
    normalized_provider = _normalize_optional_text(provider)
    normalized_environment = _normalize_optional_text(provider_environment)
    normalized_platform = _normalize_optional_text(platform)

    if normalized_provider is not None:
        clauses.append("provider = %s")
        params.append(normalized_provider)
    if normalized_environment is not None:
        clauses.append("provider_environment = %s")
        params.append(normalized_environment)
    if normalized_platform is not None:
        clauses.append("platform = %s")
        params.append(normalized_platform)
    if active_only:
        clauses.append("active is true")

    query = f"""
        {_PROVIDER_MAPPING_SELECT}
         WHERE {' AND '.join(clauses)}
         ORDER BY sellable DESC, updated_at DESC, created_at DESC, id DESC
    """

    async def _execute(active_conn: Any) -> list[CommerceProviderProductMappingRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_active_provider_mapping_for_product_key(
    product_key: str,
    *,
    provider: str,
    provider_environment: str,
    platform: str | None = None,
    conn: Any | None = None,
) -> CommerceProviderProductMappingRow | None:
    rows = await list_provider_mappings_for_product_key(
        product_key,
        provider=provider,
        provider_environment=provider_environment,
        platform=platform,
        active_only=True,
        conn=conn,
    )
    return rows[0] if rows else None


async def get_active_provider_mapping_by_provider_identity(
    identity: ProviderProductIdentity,
    *,
    conn: Any | None = None,
) -> CommerceProviderProductMappingRow | None:
    provider = _normalize_required_text(identity.provider, "provider")
    environment = _normalize_required_text(
        identity.provider_environment,
        "provider_environment",
    )
    product_id = _normalize_required_text(
        identity.provider_product_id,
        "provider_product_id",
    )
    price_id = _normalize_optional_text(identity.provider_price_id)
    platform = _normalize_optional_text(identity.platform)

    clauses = [
        "provider = %s",
        "provider_environment = %s",
        "provider_product_id = %s",
        "active is true",
    ]
    params: list[Any] = [provider, environment, product_id]
    if price_id is None:
        clauses.append("provider_price_id is null")
    else:
        clauses.append("provider_price_id = %s")
        params.append(price_id)
    if platform is not None:
        clauses.append("platform = %s")
        params.append(platform)

    query = f"""
        {_PROVIDER_MAPPING_SELECT}
         WHERE {' AND '.join(clauses)}
         ORDER BY sellable DESC, updated_at DESC, created_at DESC, id DESC
         LIMIT 1
    """

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            return _normalize_mapping(await cur.fetchone())

    async with get_conn() as cur:
        await cur.execute(query, params)
        return _normalize_mapping(await cur.fetchone())


async def list_provider_mappings_by_provider_product_id(
    *,
    provider: str,
    provider_product_id: str,
    provider_price_id: str | None = None,
    platform: str | None = None,
    active_only: bool = True,
    conn: Any | None = None,
) -> list[CommerceProviderProductMappingRow]:
    normalized_provider = _normalize_required_text(provider, "provider")
    product_id = _normalize_required_text(
        provider_product_id,
        "provider_product_id",
    )
    price_id = _normalize_optional_text(provider_price_id)
    normalized_platform = _normalize_optional_text(platform)

    clauses = [
        "provider = %s",
        "provider_product_id = %s",
    ]
    params: list[Any] = [normalized_provider, product_id]
    if price_id is None:
        clauses.append("provider_price_id is null")
    else:
        clauses.append("provider_price_id = %s")
        params.append(price_id)
    if normalized_platform is not None:
        clauses.append("platform = %s")
        params.append(normalized_platform)
    if active_only:
        clauses.append("active is true")

    query = f"""
        {_PROVIDER_MAPPING_SELECT}
         WHERE {' AND '.join(clauses)}
         ORDER BY sellable DESC,
                  provider_environment ASC,
                  updated_at DESC,
                  created_at DESC,
                  id DESC
    """

    async def _execute(active_conn: Any) -> list[CommerceProviderProductMappingRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def list_active_sellable_apple_storekit_product_matrix_rows(
    *,
    provider_environment: str,
    conn: Any | None = None,
) -> list[AppleStoreKitProductMatrixRow]:
    environment = _normalize_required_text(
        provider_environment,
        "provider_environment",
    )
    product_type_placeholders = ", ".join(["%s"] * len(_APPLE_STOREKIT_PRODUCT_TYPES))
    query = f"""
        SELECT cp.product_key,
               cp.product_type,
               cp.target_kind,
               cp.target_id,
               cp.membership_interval,
               cp.version_hash AS product_version_hash,
               cp.active AS product_active,
               cp.sellable AS product_sellable,
               cp.metadata AS product_metadata,
               mapping.id AS mapping_id,
               mapping.provider,
               mapping.provider_environment,
               mapping.platform,
               mapping.provider_product_id,
               mapping.provider_price_id,
               mapping.store_product_type,
               mapping.amount_cents,
               mapping.currency,
               mapping.version_hash AS mapping_version_hash,
               mapping.active AS mapping_active,
               mapping.sellable AS mapping_sellable,
               mapping.metadata AS mapping_metadata
          FROM app.commerce_products AS cp
          LEFT JOIN app.commerce_provider_product_mappings AS mapping
            ON mapping.product_key = cp.product_key
           AND mapping.provider = 'apple_iap'
           AND mapping.provider_environment = %s
           AND mapping.platform = 'ios'
           AND mapping.active IS TRUE
           AND mapping.sellable IS TRUE
         WHERE cp.product_type IN ({product_type_placeholders})
           AND cp.active IS TRUE
           AND cp.sellable IS TRUE
         ORDER BY CASE cp.product_type
                    WHEN 'membership_subscription' THEN 1
                    WHEN 'course_purchase' THEN 2
                    WHEN 'special_offer_purchase' THEN 3
                    WHEN 'bundle_purchase' THEN 4
                    ELSE 99
                  END,
                  cp.product_key ASC,
                  mapping.provider_product_id ASC NULLS LAST
    """
    params: list[Any] = [environment, *_APPLE_STOREKIT_PRODUCT_TYPES]

    async def _execute(active_conn: Any) -> list[AppleStoreKitProductMatrixRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def list_apple_storekit_mapping_planner_rows(
    *,
    provider_environment: str,
    conn: Any | None = None,
) -> list[AppleStoreKitMappingPlannerRow]:
    environment = _normalize_required_text(
        provider_environment,
        "provider_environment",
    )
    query = """
        WITH bundle_sources AS (
          SELECT cb.id AS bundle_id,
                 cb.title,
                 cb.price_amount_cents,
                 'sek'::text AS price_currency,
                 COALESCE(
                   array_agg(
                     cbc.course_id::text
                     ORDER BY cbc.position, cbc.course_id
                   ) FILTER (WHERE cbc.course_id IS NOT NULL),
                   ARRAY[]::text[]
                 ) AS course_ids
            FROM app.course_bundles AS cb
            LEFT JOIN app.course_bundle_courses AS cbc
              ON cbc.bundle_id = cb.id
           GROUP BY cb.id, cb.title, cb.price_amount_cents
        )
        SELECT cp.product_key,
               cp.product_type,
               cp.target_kind,
               cp.target_id,
               cp.membership_interval,
               cp.version_hash AS product_version_hash,
               cp.active AS product_active,
               cp.sellable AS product_sellable,
               cp.metadata AS product_metadata,
               CASE
                 WHEN cp.product_type = 'course_purchase'
                   THEN c.price_amount_cents
                 WHEN cp.product_type = 'special_offer_purchase'
                   THEN so.price_amount_cents
                 WHEN cp.product_type = 'bundle_purchase'
                   THEN bs.price_amount_cents
                 ELSE NULL
               END AS source_amount_cents,
               CASE
                 WHEN cp.product_type = 'course_purchase'
                   THEN c.price_currency
                 WHEN cp.product_type = 'special_offer_purchase'
                   THEN so.price_currency
                 WHEN cp.product_type = 'bundle_purchase'
                   THEN bs.price_currency
                 ELSE NULL
               END AS source_currency,
               CASE
                 WHEN cp.product_type = 'special_offer_purchase'
                   THEN so.prepared_state_hash
                 ELSE cp.version_hash
               END AS source_version_hash,
               bs.title AS bundle_title,
               bs.course_ids AS bundle_course_ids,
               mapping.id AS mapping_id,
               mapping.provider,
               mapping.provider_environment,
               mapping.platform,
               mapping.provider_product_id,
               mapping.provider_price_id,
               mapping.store_product_type,
               mapping.amount_cents,
               mapping.currency,
               mapping.version_hash AS mapping_version_hash,
               mapping.active AS mapping_active,
               mapping.sellable AS mapping_sellable,
               mapping.metadata AS mapping_metadata
          FROM app.commerce_products AS cp
          LEFT JOIN app.courses AS c
            ON cp.product_type = 'course_purchase'
           AND c.id = cp.target_id
          LEFT JOIN app.special_offers AS so
            ON cp.product_type = 'special_offer_purchase'
           AND so.id = cp.target_id
          LEFT JOIN bundle_sources AS bs
            ON cp.product_type = 'bundle_purchase'
           AND bs.bundle_id = cp.target_id
          LEFT JOIN app.commerce_provider_product_mappings AS mapping
            ON mapping.product_key = cp.product_key
           AND mapping.provider = 'apple_iap'
           AND mapping.provider_environment = %s
           AND mapping.platform = 'ios'
         WHERE cp.product_type IN (
                 'course_purchase',
                 'special_offer_purchase',
                 'bundle_purchase'
               )
           AND cp.active IS TRUE
           AND cp.sellable IS TRUE
         ORDER BY CASE cp.product_type
                    WHEN 'course_purchase' THEN 1
                    WHEN 'special_offer_purchase' THEN 2
                    WHEN 'bundle_purchase' THEN 3
                    ELSE 99
                  END,
                  cp.product_key ASC,
                  mapping.active DESC NULLS LAST,
                  mapping.sellable DESC NULLS LAST,
                  mapping.provider_product_id ASC NULLS LAST,
                  mapping.created_at ASC NULLS LAST,
                  mapping.id ASC NULLS LAST
    """
    params = [environment]

    async def _execute(active_conn: Any) -> list[AppleStoreKitMappingPlannerRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def apply_apple_storekit_provider_mapping_changes(
    *,
    upserts: Sequence[Mapping[str, Any]],
    deactivate_mapping_ids: Sequence[str],
    operator_id: str,
    confirmation_reference: str,
    conn: Any | None = None,
) -> AppleStoreKitMappingApplyResult:
    normalized_operator_id = _normalize_required_text(operator_id, "operator_id")
    normalized_confirmation = _normalize_required_text(
        confirmation_reference,
        "confirmation_reference",
    )
    normalized_upserts = [_normalize_storekit_mapping_upsert(row) for row in upserts]
    normalized_deactivate_ids = [
        _normalize_required_text(mapping_id, "mapping_id")
        for mapping_id in deactivate_mapping_ids
    ]

    async def _execute(active_conn: Any) -> AppleStoreKitMappingApplyResult:
        upserted: list[CommerceProviderProductMappingRow] = []
        deactivated: list[CommerceProviderProductMappingRow] = []
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            for mapping_id in normalized_deactivate_ids:
                metadata = Jsonb(
                    {
                        "apple_storekit_mapping_apply": {
                            "action": "deactivate",
                            "operator_id": normalized_operator_id,
                            "confirmation_reference": normalized_confirmation,
                            "source": "phase_4b_4",
                        }
                    }
                )
                await cur.execute(
                    f"""
                    UPDATE app.commerce_provider_product_mappings
                       SET active = false,
                           sellable = false,
                           metadata = metadata || %s,
                           updated_at = now()
                     WHERE id = %s::uuid
                       AND provider = 'apple_iap'
                       AND platform = 'ios'
                       AND product_key NOT LIKE 'membership:%%'
                    {_PROVIDER_MAPPING_RETURNING}
                    """,
                    (metadata, mapping_id),
                )
                row = await cur.fetchone()
                if row is not None:
                    deactivated.append(dict(row))

            for upsert in normalized_upserts:
                metadata = Jsonb(
                    {
                        "apple_storekit_mapping_apply": {
                            "action": "upsert",
                            "operator_id": normalized_operator_id,
                            "confirmation_reference": normalized_confirmation,
                            "source": "phase_4b_4",
                        }
                    }
                )
                update_params = (
                    upsert["store_product_type"],
                    upsert["amount_cents"],
                    upsert["currency"],
                    upsert["version_hash"],
                    upsert["active"],
                    upsert["sellable"],
                    metadata,
                    upsert["product_key"],
                    upsert["provider_environment"],
                    upsert["provider_product_id"],
                )
                await cur.execute(
                    f"""
                    UPDATE app.commerce_provider_product_mappings
                       SET store_product_type = %s,
                           amount_cents = %s,
                           currency = %s,
                           version_hash = %s,
                           active = %s,
                           sellable = %s,
                           metadata = metadata || %s,
                           updated_at = now()
                     WHERE product_key = %s
                       AND provider = 'apple_iap'
                       AND provider_environment = %s
                       AND platform = 'ios'
                       AND provider_product_id = %s
                       AND provider_price_id IS NULL
                       AND product_key NOT LIKE 'membership:%%'
                    {_PROVIDER_MAPPING_RETURNING}
                    """,
                    update_params,
                )
                row = await cur.fetchone()
                if row is None:
                    await cur.execute(
                        f"""
                        INSERT INTO app.commerce_provider_product_mappings (
                            product_key,
                            provider,
                            provider_environment,
                            platform,
                            provider_product_id,
                            provider_price_id,
                            store_product_type,
                            amount_cents,
                            currency,
                            version_hash,
                            active,
                            sellable,
                            metadata
                        )
                        VALUES (
                            %s,
                            'apple_iap',
                            %s,
                            'ios',
                            %s,
                            NULL,
                            %s,
                            %s,
                            %s,
                            %s,
                            %s,
                            %s,
                            %s
                        )
                        {_PROVIDER_MAPPING_RETURNING}
                        """,
                        (
                            upsert["product_key"],
                            upsert["provider_environment"],
                            upsert["provider_product_id"],
                            upsert["store_product_type"],
                            upsert["amount_cents"],
                            upsert["currency"],
                            upsert["version_hash"],
                            upsert["active"],
                            upsert["sellable"],
                            metadata,
                        ),
                    )
                    row = await cur.fetchone()
                if row is not None:
                    upserted.append(dict(row))
        return {"upserted": upserted, "deactivated": deactivated}

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            result = await _execute(active_conn)
            await active_conn.commit()
            return result
        except Exception:
            await active_conn.rollback()
            raise


def _normalize_storekit_mapping_upsert(row: Mapping[str, Any]) -> dict[str, Any]:
    product_key = _normalize_required_text(row.get("product_key"), "product_key")
    if product_key.startswith("membership:"):
        raise ValueError("membership mappings are not managed by this apply path")
    provider_environment = _normalize_required_text(
        row.get("provider_environment"),
        "provider_environment",
    )
    provider_product_id = _normalize_required_text(
        row.get("provider_product_id"),
        "provider_product_id",
    )
    store_product_type = _normalize_required_text(
        row.get("store_product_type"),
        "store_product_type",
    )
    return {
        "product_key": product_key,
        "provider_environment": provider_environment,
        "provider_product_id": provider_product_id,
        "store_product_type": store_product_type,
        "amount_cents": row.get("amount_cents"),
        "currency": _normalize_optional_text(row.get("currency")),
        "version_hash": _normalize_optional_text(row.get("version_hash")),
        "active": bool(row.get("active")),
        "sellable": bool(row.get("sellable")),
    }


__all__ = [
    "AppleStoreKitMappingApplyResult",
    "AppleStoreKitProductMatrixRow",
    "AppleStoreKitMappingPlannerRow",
    "CommerceProductRow",
    "CommerceProviderProductMappingRow",
    "ProviderProductIdentity",
    "apply_apple_storekit_provider_mapping_changes",
    "get_active_provider_mapping_by_provider_identity",
    "get_active_provider_mapping_for_product_key",
    "get_product_by_key",
    "list_active_sellable_apple_storekit_product_matrix_rows",
    "list_apple_storekit_mapping_planner_rows",
    "list_provider_mappings_by_provider_product_id",
    "list_provider_mappings_for_product_key",
]
