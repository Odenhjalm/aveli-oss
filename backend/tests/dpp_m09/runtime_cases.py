"""DPP-M09 AC03/AC07 against the running local backend over TCP: health and readiness with
the serving workers started, the issued chain readable with a real bearer, and the Pro and
Connect groups dark. Runs in the harness process after ``backend.bootstrap.run_server``."""

from datetime import datetime, timezone

import httpx

from app import auth


def _bearer(actor):
    return {"Authorization": "Bearer " + auth.create_access_token(str(actor))}


def run_tcp(base_url, state, *, worker_markers):
    results = []

    def case(name, fn, *, action, entity, expected):
        started = datetime.now(timezone.utc).isoformat()
        try:
            actual = fn()
        except Exception as exc:
            results.append({"id": "m09." + name, "status": "FAIL", "action": action, "entity": entity, "at": started,
                            "expected": expected, "actual": type(exc).__name__ + ": " + str(exc)[:200], "detail": type(exc).__name__})
        else:
            results.append({"id": "m09." + name, "status": "PASS", "action": action, "entity": entity, "at": started,
                            "expected": expected, "actual": actual, "detail": "TCP request to the running local backend"})

    with httpx.Client(base_url=base_url, timeout=10.0, trust_env=False) as http:
        def health():
            h, r = http.get("/healthz"), http.get("/readyz")
            assert h.status_code == 200 and r.status_code == 200, (h.status_code, r.status_code)
            assert len(worker_markers) == 4 and all(worker_markers.values()), worker_markers
            return "healthz %d readyz %d; workers observed in the serving process: %s" % (h.status_code, r.status_code, sorted(worker_markers))
        case("runtime.AC03_healthz_readyz_200_with_workers_started", health,
             action="GET /healthz and /readyz over TCP; each of the four serving workers observed doing prepared work in the serving process",
             entity="backend.bootstrap.run_server on the owned port",
             expected="200 and 200; practice_response, practice_report_purge, pro_activation and connect workers each observed")

        def issued_reads():
            g = http.get("/assessments/attempts/" + state["attempt_id"], headers=_bearer(state["learner"]))
            assert g.status_code == 200 and g.json()["diploma_progress"]["state"] == "issued", (g.status_code, g.text[:160])
            assert g.json()["credential"]["credential_number"] == state["credential_number"]
            q = http.get("/course-families/" + state["family"] + "/diploma-requirements", headers=_bearer(state["learner"]))
            assert q.status_code == 200 and q.json()["diploma_progress"]["state"] == "issued"
            v = http.get("/credentials/verify/" + state["credential_number"])
            assert v.status_code == 200, v.status_code
            anonymous = http.get("/assessments/attempts/" + state["attempt_id"])
            assert anonymous.status_code == 401
            return "attempt issued, requirements issued, public verification 200, anonymous 401"
        case("runtime.AC03_running_backend_serves_issued_chain_reads", issued_reads,
             action="GET attempt, requirements and verification over TCP with a real bearer", entity="the chain's issued diploma",
             expected="the running process serves the same issued state as the mounted proof")

        def dark_groups():
            codes = []
            # The own diploma on the web: the one place whose 410 can only mean a dark group.
            for path, who in (("/pro/me?context=diploma_view&surface=web&course_family_id=" + state["family"], state["learner"]),
                              ("/connect-account/me?context=diploma_view&context_ref=" + state["family"], state["learner"]),
                              ("/operator/pro/applications", state["admin"]), ("/pro/presentation-texts", None)):
                r = http.get(path, headers=_bearer(who) if who else {})
                codes.append(r.status_code)
                assert r.status_code == 410, (path.split("?")[0], r.status_code)
            return "410 on %d Pro/Connect routes in the running process" % len(codes)
        case("runtime.AC07_running_backend_keeps_pro_and_connect_groups_dark", dark_groups,
             action="GET Pro member, Connect member, Pro operator and Pro text routes over TCP", entity="the running local backend",
             expected="410 everywhere: all new groups dark in the candidate")
    return results
