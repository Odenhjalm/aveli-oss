from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row


async def get_public_offer_social_preview_row(
    conn: Any,
    *,
    special_offer_id: UUID | str,
) -> dict[str, Any] | None:
    query = """
        select
            r.special_offer_id,
            r.product_title,
            r.product_description,
            r.product_tagline,
            r.lifecycle_status,
            r.product_title_ready,
            r.product_surface_ready_for_discovery,
            r.usable_package_description_text as package_description,
            r.usable_image_source_kind,
            r.usable_selected_key_art,
            r.active_source_art_generation_id as key_art_generation_id,
            r.usable_image_media_asset_id as key_art_media_asset_id,
            r.usable_image_playback_object_path as source_media_playback_object_path,
            'jpg'::text as source_media_playback_format,
            r.usable_image_content_hash as source_media_content_hash,
            g.metadata #>> '{provider_capability,output_size}' as key_art_output_size
          from app.special_offer_prepare_readiness_surface as r
          left join app.special_offer_key_art_generations as g
            on g.id = r.active_source_art_generation_id
         where r.special_offer_id = %s::uuid
           and r.lifecycle_status = 'active'
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (str(special_offer_id),))
        row = await cur.fetchone()
    return dict(row) if row else None


__all__ = ["get_public_offer_social_preview_row"]
