"""DPP-M09 AC07 on the mounted routes with real bearers: every new Pro and Connect group is
dark in the candidate, the member groups light without the reviewer groups and answer only
at the own diploma on the web (Pro order amendment), an admin without a current reviewer
grant is refused with pro_reviewer_not_authorized, and a granted reviewer in the old
conflict circle and the family teacher are admitted (review amendment)."""

from uuid import uuid4

from app.repositories import pro as pro_repo
from app.routes import pro as pro_routes
from app.services import connect_account_service as cs
from app.services import pro_text_catalog
from tests.dpp_m09 import fixtures as fx
from tests.dpp_p03 import fixtures as p03


async def run(conn, connect=None):
    results = []
    d = await fx.round45(conn)
    learner, admin, admin2 = str(d["learner"]), str(d["admin"]), str(d["admin2"])
    await p03.terms(conn)
    await p03.profile(conn, d["learner"])
    await p03.answer(conn, d, "yes")
    await p03.submit(conn, d, await p03.svc(conn).projection(learner))
    application = await pro_repo.application_in_state(conn, d["learner"], "submitted")
    flags = pro_routes.MEMBER_GROUPS_LIT, pro_routes.REVIEW_GROUPS_LIT, cs.MEMBER_GROUPS_LIT, pro_text_catalog.P10A_PENDING
    member_query = "?context=diploma_view&surface=web&course_family_id=" + str(d["family"])

    async with fx.client() as http:
        async def all_dark():
            probes = [
                ("GET", "/pro/me" + member_query, learner), ("POST", "/pro/answers", learner), ("GET", "/pro/application-terms/current", learner),
                ("GET", "/pro/presentation-texts", None), ("POST", "/pro/presentations", learner), ("GET", "/pro/commands/" + str(uuid4()), learner),
                ("POST", "/pro/applications/" + str(application["id"]) + "/submissions", learner),
                ("GET", "/operator/pro/applications", admin), ("GET", "/operator/pro/applications/" + str(application["id"]), admin),
                ("POST", "/operator/pro/applications/" + str(application["id"]) + "/decisions", admin), ("GET", "/operator/pro/accounts", admin),
                ("GET", "/operator/pro/accounts/" + learner, admin), ("POST", "/operator/pro/accounts/" + learner + "/suspensions", admin),
                ("POST", "/operator/pro/accounts/" + learner + "/reinstatement-decisions", admin), ("GET", "/operator/pro/commands/" + str(uuid4()), admin),
                ("GET", "/connect-account/me?context=diploma_view&context_ref=" + str(d["family"]), learner),
                ("POST", "/connect-account/teacher-requests", learner),
                ("POST", "/connect-account/onboarding-links", learner), ("POST", "/connect-account/status-refreshes", learner),
                ("GET", "/connect-account/texts", None), ("POST", "/connect-account/closure-requests", learner),
            ]
            codes = []
            for method, path, who in probes:
                r = await http.request(method, path, headers=fx.bearer(who) if who else {}, json={} if method == "POST" else None)
                codes.append(r.status_code)
                fx.require(r.status_code == 410, (method, path.split("?")[0], r.status_code))
            fx.require(pro_routes.MEMBER_GROUPS_LIT is False and pro_routes.REVIEW_GROUPS_LIT is False and cs.MEMBER_GROUPS_LIT is False and cs.TEACHER_GROUPS_LIT is False)
            return "%d routes answered 410 in the candidate's posture: all 15 Pro routes and 6 Connect member routes (p04:http_cases probes all 14 Connect routes)" % len(codes)
        await fx.case(results, "reviewer.AC07_all_new_pro_and_connect_groups_dark_410", all_dark,
                      action="GET/POST all fifteen Pro routes (seven member, eight operator) and six Connect member routes with real bearers",
                      entity="the mounted application in the candidate's flags", expected="410 on every probe; all four lighting flags False")

        async def member_lit_without_reviewer():
            pro_routes.MEMBER_GROUPS_LIT = True
            pro_text_catalog.P10A_PENDING = frozenset()
            try:
                me = await http.get("/pro/me" + member_query, headers=fx.bearer(learner))
                fx.require(me.status_code == 200 and me.json()["data"]["status"] == "applied", (me.status_code, me.text[:160]))
                queue = await http.get("/operator/pro/applications", headers=fx.bearer(admin))
                fx.require(queue.status_code == 410, queue.status_code)
                account = await http.get("/operator/pro/accounts/" + learner, headers=fx.bearer(admin))
                fx.require(account.status_code == 410)
            finally:
                pro_routes.MEMBER_GROUPS_LIT, pro_text_catalog.P10A_PENDING = flags[0], flags[3]
            dark_again = await http.get("/pro/me" + member_query, headers=fx.bearer(learner))
            fx.require(dark_again.status_code == 410)
            return "member read 200 while every reviewer route stayed 410; dark again after"
        await fx.case(results, "reviewer.AC07_member_groups_lit_without_reviewer_groups", member_lit_without_reviewer,
                      action="light the member groups in-process, read /pro/me and the operator routes", entity="the mounted application",
                      expected="member 200, reviewer 410, restored to dark")

        async def only_at_the_own_diploma():
            family = str(d["family"])
            elsewhere = ["?context=requirements_view&surface=web&course_family_id=" + family,
                         "?context=final_exam_result&surface=web&attempt_id=" + str(d["attempt"]),
                         "?context=diploma_view&course_family_id=" + family, "?context=diploma_view&surface=ios&course_family_id=" + family]
            pro_routes.MEMBER_GROUPS_LIT = True
            pro_text_catalog.P10A_PENDING = frozenset()
            try:
                here = await http.get("/pro/me" + member_query, headers=fx.bearer(learner))
                fx.require(here.status_code == 200, (here.status_code, here.text[:160]))
                for query in elsewhere:
                    r = await http.get("/pro/me" + query, headers=fx.bearer(learner))
                    fx.require(r.status_code == 410, (query, r.status_code, r.text[:120]))
            finally:
                pro_routes.MEMBER_GROUPS_LIT, pro_text_catalog.P10A_PENDING = flags[0], flags[3]
            return "200 at the own diploma on the web; 410 at the exam result, the requirement list and for a client that does not name itself as the web"
        await fx.case(results, "reviewer.AC07_lit_member_groups_answer_only_at_the_own_diploma_on_the_web", only_at_the_own_diploma,
                      action="light the member groups in-process and read /pro/me at the own diploma, at the two earlier places, and at the diploma without the web surface",
                      entity="the mounted application", expected="200 at the diploma on the web, 410 everywhere else, restored to dark")

        async def admin_without_grant():
            pro_routes.REVIEW_GROUPS_LIT = True
            try:
                for method, path in (("GET", "/operator/pro/applications"), ("GET", "/operator/pro/applications/" + str(application["id"])),
                                     ("GET", "/operator/pro/accounts/" + learner)):
                    r = await http.request(method, path, headers=fx.bearer(admin))
                    fx.require(r.status_code == 403 and r.json()["detail"]["code"] == "pro_reviewer_not_authorized", (path, r.status_code, r.text[:120]))
                decision = await http.post("/operator/pro/applications/" + str(application["id"]) + "/decisions", headers=fx.bearer(admin),
                                           json={"command_id": str(uuid4()), "expected_revision": str(application["revision"]), "outcome": "approve", "reason_code": None})
                fx.require(decision.status_code == 403 and decision.json()["detail"]["code"] == "pro_reviewer_not_authorized", decision.status_code)
                fx.require(await pro_repo.one(conn, "select 1 from app.pro_review_decisions where user_id=%s", (d["learner"],)) is None)
                member = await http.get("/pro/me" + member_query, headers=fx.bearer(learner))
                fx.require(member.status_code == 410, "lighting the reviewer groups never lights the member groups")
                await p03.grant(conn, d["admin"], d["admin2"])
                queue = await http.get("/operator/pro/applications", headers=fx.bearer(admin))
                fx.require(queue.status_code == 200 and any(i["application_ref"] == str(application["id"]) for i in queue.json()["data"]["items"]))
            finally:
                pro_routes.REVIEW_GROUPS_LIT = flags[1]
            return "403 pro_reviewer_not_authorized on reads and the decision; granted admin reads the queue"
        await fx.case(results, "reviewer.AC07_admin_without_grant_denied_pro_reviewer_not_authorized", admin_without_grant,
                      action="reviewer routes as an admin without a grant, then with a signed grant", entity="the learner's submitted application",
                      expected="403 pro_reviewer_not_authorized, no decision row, 200 after the grant")

        async def three_bases():
            # DPP-C4-PRO-REVIEW-AUTHORITY-AMENDMENT-v1: the course-teacher conflict is gone, and the
            # family teacher reviews their own student without a grant or the admin role.
            await p03.second_family(conn, d, teacher=d["admin2"], with_attempt_by=d["learner"])
            await p03.grant(conn, d["admin2"], d["admin"])
            teacher = str(d["teacher"])
            path = "/operator/pro/applications/" + str(application["id"])
            pro_routes.REVIEW_GROUPS_LIT = True
            try:
                queue = await http.get("/operator/pro/applications", headers=fx.bearer(admin2))
                fx.require(queue.status_code == 200)
                item = next(i for i in queue.json()["data"]["items"] if i["application_ref"] == str(application["id"]))
                fx.require(item["decision_block"] == "none" and item["subject_display"], item.get("decision_block"))
                read = await http.get(path, headers=fx.bearer(admin2))
                fx.require(read.status_code == 200, (read.status_code, read.text[:120]))
                account = await http.get("/operator/pro/accounts/" + learner, headers=fx.bearer(admin2))
                fx.require(account.status_code == 200, account.status_code)
                own_queue = await http.get("/operator/pro/applications", headers=fx.bearer(teacher))
                fx.require(own_queue.status_code == 200 and [i["application_ref"] for i in own_queue.json()["data"]["items"]] == [str(application["id"])],
                           (own_queue.status_code, own_queue.text[:160]))
                own_read = await http.get(path, headers=fx.bearer(teacher))
                fx.require(own_read.status_code == 200, own_read.status_code)
                closed = await http.get("/operator/pro/accounts/" + learner, headers=fx.bearer(teacher))
                fx.require(closed.status_code == 403, closed.status_code)  # the account routes keep the admin entry
                for target in ("/operator/pro/applications", path):
                    r = await http.get(target, headers=fx.bearer(str(d["recipient"])))
                    fx.require(r.status_code == 403 and r.json()["detail"]["code"] == "pro_reviewer_not_authorized", (target, r.status_code))
                approval = {"expected_revision": str(application["revision"]), "outcome": "approve", "reason_code": None}
                # The applicant holds a diploma and may review others, never themselves.
                applicant = await http.get("/operator/pro/applications", headers=fx.bearer(learner))
                fx.require(applicant.status_code == 200 and applicant.json()["data"]["items"] == [], (applicant.status_code, applicant.text[:120]))
                for own in (await http.get(path, headers=fx.bearer(learner)),
                            await http.post(path + "/decisions", headers=fx.bearer(learner), json={"command_id": str(uuid4()), **approval})):
                    fx.require(own.status_code == 409 and own.json()["detail"]["code"] == "pro_review_conflict_of_interest", (own.status_code, own.text[:120]))
                decision = await http.post(path + "/decisions", headers=fx.bearer(teacher), json={"command_id": str(uuid4()), **approval})
                fx.require(decision.status_code == 201, (decision.status_code, decision.text[:160]))
                row = await pro_repo.one(conn, "select review_basis, authority_event_id from app.pro_review_decisions where user_id=%s", (d["learner"],))
                fx.require(row["review_basis"] == "course_teacher" and row["authority_event_id"] is None)
                fx.no_private(queue.text + read.text + account.text + own_queue.text + own_read.text + decision.text)
            finally:
                pro_routes.REVIEW_GROUPS_LIT = flags[1]
            return "granted circle reviewer reads; the family teacher reads and approves on course_teacher; no account read; the applicant 409 on the own application; a member without diploma 403"
        await fx.case(results, "reviewer.AC07_course_teacher_and_granted_circle_reviewer_admitted", three_bases,
                      action="a granted reviewer who teaches a family the learner attempted, the learner's family teacher, the applicant and a member without diploma use the reviewer routes",
                      entity="the learner's submitted application",
                      expected="granted reviewer 200 on queue, read and account; family teacher 200 on queue and read, 403 on account, 201 on approve with basis course_teacher; applicant an empty queue and 409 on the own application; member 403")
    pro_routes.MEMBER_GROUPS_LIT, pro_routes.REVIEW_GROUPS_LIT, cs.MEMBER_GROUPS_LIT, pro_text_catalog.P10A_PENDING = flags
    return results
