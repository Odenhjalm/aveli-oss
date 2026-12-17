"""Exercise O3's private browser handoff entirely on loopback."""
import asyncio
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest
from app.services import connect_provider_adapter as adapter
from tests.dpp_p08a import sandbox_cases as cases


@pytest.mark.parametrize("scenario", ["renew_then_return", "no_action", "renewal_limit"])
def test_refresh_requires_current_offered_action_and_operator_click(tmp_path, monkeypatch, scenario):
    async def exercise():
        hint = tmp_path / "hosted-local.json"
        issued = []
        refresh_reads = []
        provider = SimpleNamespace(ids={"owned": "bound"}, ttl=[], expected_link_account=None,
                                   requests={"owned": ({"capabilities": adapter.CAPABILITIES}, "key")})

        async def link(_conn, actor, context, family):
            assert (actor, context, family, provider.expected_link_account) == (
                "learner", "diploma_view", "family", "bound")
            issued.append(adapter.return_urls(context, family))
            provider.ttl.append(300)
            return {"url": f"https://connect.stripe.com/synthetic-{len(issued)}"}, None

        async def refresh(_conn, actor, context, family):
            refresh_reads.append((actor, context, family))
            actions = [] if scenario == "no_action" else [
                {"kind": "open_onboarding", "target": {"context": context, "context_ref": family}}]
            return {"actions": actions}, None, False  # S03c served a recent, valid observation.

        async def snapshot(*_args):
            return {"country": "SE", "details_submitted": False}

        monkeypatch.setattr(cases, "link", link)
        monkeypatch.setattr(cases, "refresh", refresh)
        monkeypatch.setattr(cases, "account_snapshot", snapshot)
        monkeypatch.setattr(cases, "observe_account", lambda *_args: "onboarding_required")
        task = asyncio.create_task(cases.observe_hosted(None, {"learner": "learner", "diploma_family": "family"},
                                   provider, None, SimpleNamespace(hosted_hint_file=hint), "owned", 12))
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5) as browser:
            try:
                while not hint.exists():
                    if task.done():
                        await task
                    await asyncio.sleep(.01)
                first = landing = json.loads(hint.read_bytes())["local_landing"]
                while True:
                    parsed = urlsplit(landing)
                    assert (await browser.get(landing)).status_code == 200
                    count = len(issued)
                    assert (await browser.post(landing)).status_code == 403
                    assert len(issued) == count
                    click = await browser.post(landing, headers={"Origin": "http://" + parsed.netloc})
                    assert click.status_code == 303 and len(issued) == count + 1
                    assert (await browser.post(landing, headers={"Origin": "http://" + parsed.netloc})).status_code == 410
                    if scenario == "renew_then_return" and count == 1:
                        # A late "return" from the first link cannot finish the new one.
                        assert (await browser.get(issued[0]["return_url"])).status_code == 410
                        # The photo bound to the expired landing is likewise ineligible.
                        photo = b"\xff\xd8\xffsynthetic"
                        (tmp_path / "hosted-country.jpg").write_bytes(photo)
                        (tmp_path / "hosted-country.json").write_text(json.dumps({
                            "landing_sha256": hashlib.sha256(first.encode()).hexdigest(),
                            "screenshot_sha256": hashlib.sha256(photo).hexdigest(), "view": "business_location",
                            "displayed_country": "SE", "country_control": "fixed"}))
                        assert (await browser.get(issued[-1]["return_url"])).status_code == 200
                        break
                    response = await browser.get(issued[-1]["refresh_url"])
                    if scenario == "no_action" or count == 2:
                        assert response.status_code == 200 and "ingen fortsatt testlänk" in response.text
                        break
                    assert response.status_code == 303
                    landing = response.headers["location"]
                    assert landing != first and landing == json.loads(hint.read_bytes())["local_landing"]
                    assert "Fortsätt till Stripe" in (await browser.get(landing)).text
                    assert len(issued) == count + 1  # A refreshed projection alone cannot issue another link.
                hosted = await task
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        expected = {"renew_then_return": ["refresh", "return"], "no_action": ["refresh"],
                    "renewal_limit": ["refresh", "refresh", "refresh"]}[scenario]
        assert [a["outcome"] for a in hosted["attempts"]] == expected
        assert len(set(x["return_url"] for x in issued)) == len(issued) == len(expected)
        assert refresh_reads == [("learner", "diploma_view", "family")] * expected.count("refresh")
        for attempt in hosted["attempts"]:
            if attempt["outcome"] == "refresh":
                assert attempt["refresh_provider_read"] is False
                assert attempt["projection_offered_link"] == (scenario != "no_action")
            assert attempt["issued_at"] <= attempt["dispatched_at"] <= attempt["callback_at"]
            assert attempt["provider_lifetime_seconds"] == 300
        assert hosted["return_seen"] == (scenario == "renew_then_return")
        assert hosted["refresh_seen"] and hosted["country"]["result"] == "NOT_VERIFIED"
        assert not hint.exists()
    asyncio.run(exercise())


@pytest.mark.parametrize("reads,expected", [([False, True], True), ([False, False], False), ([True], True)])
def test_return_receipt_requires_an_actual_provider_read(monkeypatch, reads, expected):
    observed = iter(reads)
    waits = []

    async def refresh(*_):
        return {"status": "onboarding_required"}, None, next(observed)

    async def sleep(delay):
        waits.append(delay)

    monkeypatch.setattr(cases, "refresh", refresh)
    monkeypatch.setattr(cases.asyncio, "sleep", sleep)
    assert asyncio.run(cases.provider_read_after_return(None, "own", "family")) is expected
    assert waits == ([] if reads[0] else [cases.connect.MIN_REFRESH_INTERVAL_SECONDS + 0.1])
    assert list(observed) == []
