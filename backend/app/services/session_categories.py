"""A teacher owns one category per name, independently of any commercial right."""

from ..repositories import pro as repo
from fastapi import HTTPException


async def owned(conn, user):
    rows = await repo.many(
        conn,
        "select id,name from app.teacher_session_categories where author_user_id=%s order by lower(name),id",
        (user,),
    )
    return [{"id": str(r["id"]), "name": r["name"]} for r in rows]


async def resolve(conn, user, category_id, name):
    """Call under the seller subject lock, in the same transaction as the offer."""
    if category_id is None and name is None:
        return None  # Older offers and clients predate the optional grouping.
    subject = await repo.subject(conn, user)
    if (
        not subject
        or subject["role"] != "teacher"
        or subject["deletion_state"] != "active"
    ):
        raise HTTPException(403, "Endast en aktiv lärare kan använda egna kategorier.")
    if category_id and name is not None:
        raise HTTPException(422, "Välj en kategori eller ange ett nytt namn.")
    if category_id:
        row = await repo.one(
            conn,
            "select id from app.teacher_session_categories where id=%s and author_user_id=%s",
            (category_id, user),
        )
        if not row:
            raise HTTPException(404, "Kategorin finns inte.")
    else:
        name = " ".join(name.split())
        if not 1 <= len(name) <= 120 or not name.isprintable():
            raise HTTPException(422, "Ange ett kategorinamn med högst 120 tecken.")
        row = await repo.one(
            conn,
            "select id from app.teacher_session_categories where author_user_id=%s and lower(name)=lower(%s)",
            (user, name),
        )
        if not row:
            row = await repo.one(
                conn,
                "insert into app.teacher_session_categories(author_user_id,name) values(%s,%s) returning id",
                (user, name),
            )
    return row["id"]


async def add_names(conn, offers):
    ids = {offer["category_id"] for offer in offers if offer.get("category_id")}
    if not ids:
        return
    rows = await repo.many(
        conn,
        "select id,name from app.teacher_session_categories where id=any(%s::uuid[])",
        (list(ids),),
    )
    names = {str(r["id"]): r["name"] for r in rows}
    for offer in offers:
        offer["category_name"] = names.get(offer["category_id"])
