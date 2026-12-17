
SALES_MANDATE = "AS-Alex-EGENPUBLICERING-2026-12-03"
SALES_JOIN = f"""
 left join lateral (select g.id,g.granted_at,g.revoked_at from app.company_session_performers g
   where g.performer_user_id=s.provider_subject_id and g.decision_ref='{SALES_MANDATE}'
   order by g.granted_at,g.id limit 1) sales on true
"""
SALES_COLUMNS = """sales.id as sales_grant_id, sales.revoked_at is null as sales_grant_active,
        coalesce(v.created_at < sales.granted_at,false) as test_artifact"""
