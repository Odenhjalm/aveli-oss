"""Optional contract checks for a locally supplied bootstrap implementation.

Place a trusted, import-safe implementation in backend/local_integrations/
bootstrap_guard.py and set AVELI_TEST_BOOTSTRAP_GUARD=1 for this test process.
Use only an isolated environment with synthetic data and no live credentials.
The cases check local guards and simulated evidence. They cannot establish
that an actual service is ready.
"""

from __future__ import annotations

import argparse
from contextlib import asynccontextmanager, redirect_stderr
from copy import deepcopy
import importlib.util
import io
import os
from pathlib import Path
from types import SimpleNamespace
import unittest


def setUpModule() -> None:
    """Load a trusted local target only after collection and explicit opt-in."""
    global runner
    if os.environ.get("AVELI_TEST_BOOTSTRAP_GUARD") != "1":
        raise unittest.SkipTest("Optional bootstrap guard checks require AVELI_TEST_BOOTSTRAP_GUARD=1")

    target = Path(__file__).resolve().parents[1] / "local_integrations" / "bootstrap_guard.py"
    if not target.is_file() or target.resolve() != target:
        raise RuntimeError("Provide a regular backend/local_integrations/bootstrap_guard.py file")
    spec = importlib.util.spec_from_file_location("dipl_local_bootstrap_guard", target)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load the local bootstrap guard")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)


def canonical_environment():
    return {
        **runner.PROCESS_GUARDS,
        **{key: runner.CANONICAL_DATABASE_URL for key in runner.REQUIRED_DATABASE_KEYS},
        "AVELI_REQUIRES_CAPABILITIES": "local:database,local:backend-runtime",
    }


def canonical_evidence():
    return (
        {"ok": True, "message": "Backend responding", "surface": "canonical-runtime"},
        {
            "ok": True,
            "database": "ready",
            "bootstrap": {
                "baseline_mode": "V2",
                "baseline_profile": "local_dev",
                "baseline_state": "verified",
                "schema_hash": "a" * 64,
                "runtime_verification": {"runtime_verify_status": "verified"},
            },
        },
    )


class ProcessGuardsTest(unittest.TestCase):
    def test_explicit_canonical_local_environment_is_accepted(self):
        runner.validate_environment(canonical_environment())

    def test_every_process_guard_is_mandatory_before_cleanup(self):
        for key in runner.PROCESS_GUARDS:
            with self.subTest(key=key):
                environment = canonical_environment()
                del environment[key]
                with self.assertRaisesRegex(
                    runner.BootstrapRefused, "process_guards_required"
                ):
                    runner.prepare_process_environment(
                        environment, output=Path("unused")
                    )

    def test_missing_or_conflicting_database_binding_is_refused(self):
        for key in runner.REQUIRED_DATABASE_KEYS:
            for value in (None, "postgresql://example.invalid/aveli_test"):
                with self.subTest(key=key, present=value is not None):
                    environment = canonical_environment()
                    if value is None:
                        del environment[key]
                    else:
                        environment[key] = value
                    with self.assertRaisesRegex(
                        runner.BootstrapRefused, "database_bindings_required"
                    ):
                        runner.validate_environment(environment)

    def test_conflicting_alias_and_components_cannot_be_hidden_by_cleanup(self):
        for key, value, reason in (
            (
                "ALTERNATE_DB_URL",
                "postgresql://example.invalid/elsewhere",
                "conflicting_database_url",
            ),
            ("PGHOST", "example.invalid", "conflicting_database_component"),
            ("PGDATABASE", "production", "conflicting_database_component"),
            ("DATABASE_PORT", "6543", "conflicting_database_component"),
        ):
            with self.subTest(key=key):
                environment = canonical_environment() | {key: value}
                with self.assertRaisesRegex(runner.BootstrapRefused, reason):
                    runner.prepare_process_environment(
                        environment, output=Path("unused")
                    )

    def test_cloud_and_test_processes_are_not_runtime_proof(self):
        for key, reason in (
            ("FLY_APP_NAME", "cloud_runtime_refused"),
            ("K_SERVICE", "cloud_runtime_refused"),
            ("PYTEST_CURRENT_TEST", "test_process_cannot_prove_runtime_bootstrap"),
            (
                "AVELI_BACKEND_TEST_PROCESS",
                "test_process_cannot_prove_runtime_bootstrap",
            ),
        ):
            with self.subTest(key=key):
                with self.assertRaisesRegex(runner.BootstrapRefused, reason):
                    runner.validate_environment(
                        canonical_environment() | {key: "present"}
                    )

    def test_capability_declaration_cannot_be_missing_broadened_or_duplicated(self):
        for value in (
            "",
            "local:database",
            "local:database,local:backend-runtime,external:email",
            "local:database,local:backend-runtime,local:database",
        ):
            with self.subTest(value=value):
                environment = canonical_environment() | {
                    "AVELI_REQUIRES_CAPABILITIES": value
                }
                with self.assertRaisesRegex(
                    runner.BootstrapRefused, "exact_local_capability"
                ):
                    runner.validate_environment(environment)

    def test_cleanup_removes_provider_proxy_and_libpq_service_configuration(self):
        inherited = canonical_environment() | {
            "PATH": "synthetic-path",
            "RESEND_API_KEY": "synthetic",
            "SUPABASE_SERVICE_ROLE_KEY": "synthetic",
            "HTTP_PROXY": "http://example.invalid",
            "HTTPS_PROXY": "http://example.invalid",
            "PGSERVICE": "synthetic",
            "PGSERVICEFILE": "synthetic",
            "PGPASSFILE": "synthetic",
            "PGOPTIONS": "-c default_transaction_read_only=on",
            "PYTHONPATH": "synthetic",
            "REDIS_URL": "redis://example.invalid",
            "SENTRY_DSN": "synthetic",
            "AVELI_RUNTIME_VERIFY_NO_WRITE": "false",
        }
        prepared = runner.prepare_process_environment(inherited, output=Path("outside"))
        for key in (
            set(inherited)
            - set(canonical_environment())
            - {"PATH", "AVELI_RUNTIME_VERIFY_NO_WRITE"}
        ):
            with self.subTest(key=key):
                self.assertNotIn(key, prepared)
        self.assertEqual(prepared["PATH"], "synthetic-path")
        self.assertEqual(prepared["AVELI_RUNTIME_VERIFY_NO_WRITE"], "true")
        self.assertEqual(prepared["MEDIA_ROOT"], str(Path("outside") / "media"))
        self.assertNotIn("PGOPTIONS", prepared)
        self.assertEqual(inherited["AVELI_RUNTIME_VERIFY_NO_WRITE"], "false")


class IsolatedDatabaseTest(unittest.TestCase):
    name = "aveli_sl05_0123456789abcdef0123456789abcdef"

    def isolated_environment(self):
        url = f"postgresql://postgres:postgres@127.0.0.1:5432/{self.name}"
        return canonical_environment() | dict.fromkeys(
            runner.REQUIRED_DATABASE_KEYS, url
        )

    def test_explicit_scratch_binding_survives_cleanup_with_no_default_database_left(
        self,
    ):
        prepared = runner.prepare_process_environment(
            self.isolated_environment(), output=Path("outside"), database_name=self.name
        )
        runner.validate_environment(prepared, database_name=self.name)
        for key in runner.REQUIRED_DATABASE_KEYS:
            self.assertEqual(
                prepared[key],
                f"postgresql://postgres:postgres@127.0.0.1:5432/{self.name}",
            )
        for key in ("DATABASE_NAME", "PGDATABASE"):
            self.assertEqual(prepared[key], self.name)
        self.assertEqual(prepared["AVELI_RUNTIME_VERIFY_NO_WRITE"], "true")
        self.assertNotIn("aveli_test", prepared.values())
        self.assertEqual(runner.DATABASE_COMPONENTS["PGDATABASE"], "aveli_test")
        runner.validate_environment(canonical_environment())

    def test_each_url_must_explicitly_match_the_requested_scratch_database(self):
        other = "postgresql://postgres:postgres@127.0.0.1:5432/aveli_sl05_" + "f" * 32
        for key in runner.REQUIRED_DATABASE_KEYS:
            for value in (runner.CANONICAL_DATABASE_URL, other):
                with self.subTest(key=key, value=value):
                    env = self.isolated_environment() | {key: value}
                    with self.assertRaisesRegex(
                        runner.BootstrapRefused, "database_bindings_required"
                    ):
                        runner.prepare_process_environment(
                            env, output=Path("outside"), database_name=self.name
                        )

    def test_stale_components_aliases_and_implicit_scratch_selection_are_refused(self):
        for key in ("DATABASE_NAME", "PGDATABASE"):
            with self.subTest(key=key):
                with self.assertRaisesRegex(
                    runner.BootstrapRefused, "conflicting_database_component"
                ):
                    runner.validate_environment(
                        self.isolated_environment() | {key: "aveli_test"},
                        database_name=self.name,
                    )
        with self.assertRaisesRegex(
            runner.BootstrapRefused, "conflicting_database_url"
        ):
            runner.validate_environment(
                self.isolated_environment()
                | {"OTHER_DB_URL": runner.CANONICAL_DATABASE_URL},
                database_name=self.name,
            )
        with self.assertRaisesRegex(
            runner.BootstrapRefused, "database_bindings_required"
        ):
            runner.validate_environment(self.isolated_environment())

    def test_database_option_rejects_shared_remote_and_malformed_names_before_startup(
        self,
    ):
        self.assertEqual(runner.requested_database_name(self.name), self.name)
        for name in (
            "aveli_test",
            "aveli_local",
            "postgres",
            "",
            "aveli_sl05_" + "a" * 31,
            "aveli_sl05_" + "a" * 33,
            "aveli_sl05_" + "A" * 32,
            self.name + "?host=example.invalid",
            "postgresql://example.invalid/" + self.name,
            self.name + "\n",
        ):
            with self.subTest(name=name):
                with self.assertRaises(argparse.ArgumentTypeError):
                    runner.database_binding(name)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as refused:
            runner.main(
                [
                    "--output-dir",
                    "/must-not-be-created",
                    "--database-name",
                    "aveli_test",
                ]
            )
        self.assertEqual(refused.exception.code, 2)


class NetworkPolicyTest(unittest.TestCase):
    def test_only_numeric_ipv4_loopback_socket_targets_are_accepted(self):
        for event in (
            "socket.connect",
            "socket.bind",
            "socket.sendto",
            "socket.sendmsg",
        ):
            with self.subTest(event=event):
                runner.network_policy(event, (object(), ("127.0.0.1", 5432)))
                for target in (
                    ("example.invalid", 80),
                    ("0.0.0.0", 8080),
                    ("::1", 8080),
                    "/tmp/socket",
                ):
                    with self.assertRaisesRegex(
                        runner.BootstrapRefused, "non_loopback_network"
                    ):
                        runner.network_policy(event, (object(), target))

    def test_external_dns_and_child_process_escape_are_refused(self):
        runner.network_policy("socket.getaddrinfo", ("127.0.0.1", 5432, 0, 0, 0))
        for event, arguments in (
            ("socket.getaddrinfo", ("localhost", 5432, 0, 0, 0)),
            ("socket.gethostbyname", ("example.invalid",)),
            ("socket.getnameinfo", (("127.0.0.1", 5432), 0)),
            ("subprocess.Popen", ("synthetic",)),
            ("os.system", ("synthetic",)),
        ):
            with self.subTest(event=event):
                with self.assertRaises(runner.BootstrapRefused):
                    runner.network_policy(event, arguments)

    def test_environment_file_open_is_blocked_without_reading_any_file(self):
        for name in (".env", ".env.local", "runtime.env", ".ENV"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(
                    runner.BootstrapRefused, "environment_file_access"
                ):
                    runner.network_policy("open", (name, "r", 0))
        runner.network_policy("open", ("public_source.py", "r", 0))

    def test_http_redirects_cannot_escape_original_endpoint(self):
        with self.assertRaisesRegex(runner.BootstrapRefused, "health_redirect_refused"):
            runner.NoRedirects().redirect_request(
                None, None, 302, "redirect", {}, "http://example.invalid"
            )

    def test_non_health_http_path_is_rejected_before_network(self):
        with self.assertRaisesRegex(
            runner.BootstrapRefused, "only_health_readiness_reads"
        ):
            runner.read_health_http(12345, "/auth/login")


class RuntimeEvidenceTest(unittest.TestCase):
    def test_real_runtime_verified_shape_is_accepted(self):
        runner.validate_runtime_evidence(*canonical_evidence())

    def test_custom_lifespan_or_merely_healthy_process_cannot_pass(self):
        health, ready = canonical_evidence()
        for bad_ready in (
            {"ok": True},
            {"ok": True, "database": "ready"},
            {"ok": True, "database": "ready", "bootstrap": {"fixture": True}},
        ):
            with self.subTest(ready=bad_ready):
                with self.assertRaises(runner.BootstrapRefused):
                    runner.validate_runtime_evidence(health, bad_ready)
        with self.assertRaisesRegex(
            runner.BootstrapRefused, "canonical_health_evidence"
        ):
            runner.validate_runtime_evidence({"ok": True}, ready)

    def test_replay_status_is_not_substituted_for_runtime_verification(self):
        health, ready = canonical_evidence()
        ready["bootstrap"]["baseline_state"] = "replayed"
        with self.assertRaisesRegex(
            runner.BootstrapRefused, "real_verified_bootstrap_evidence"
        ):
            runner.validate_runtime_evidence(health, ready)

    def test_missing_schema_or_failed_runtime_verifier_cannot_pass(self):
        health, ready = canonical_evidence()
        for digest in (None, "a" * 63, "z" * 64):
            candidate = deepcopy(ready)
            candidate["bootstrap"]["schema_hash"] = digest
            with self.subTest(digest=digest):
                with self.assertRaisesRegex(
                    runner.BootstrapRefused, "schema_hash_evidence"
                ):
                    runner.validate_runtime_evidence(health, candidate)
        for status in ("passed", "pending", "failed", None):
            candidate = deepcopy(ready)
            candidate["bootstrap"]["runtime_verification"]["runtime_verify_status"] = (
                status
            )
            with self.subTest(status=status):
                with self.assertRaisesRegex(
                    runner.BootstrapRefused, "real_runtime_verification_evidence"
                ):
                    runner.validate_runtime_evidence(health, candidate)

    def worker_fixture(self):
        return SimpleNamespace(
            _local_background_workers=lambda: [
                (name, None, None) for name in runner.WORKER_MODULE_NAMES
            ],
            **{
                name: SimpleNamespace(_worker_task=None)
                for name in runner.WORKER_MODULE_NAMES.values()
            },
        )

    def test_worker_standby_and_disabled_states_are_explicit(self):
        app = self.worker_fixture()
        app.safe_removal_worker = SimpleNamespace(
            _verification_mode=True,
            _worker_task=SimpleNamespace(
                done=lambda: False,
                get_coro=lambda: SimpleNamespace(__name__="_verification_idle_loop"),
            ),
        )
        evidence = runner.worker_standby_evidence(app)
        self.assertEqual(len(evidence), 9)
        self.assertEqual(evidence["safe_removal"], "verification_idle_no_write")
        self.assertEqual(
            evidence["teacher_student_import_audience"], "disabled_or_skipped"
        )

    def test_active_polling_or_failed_idle_task_refuses_success(self):
        for mode, done, coroutine_name in (
            (False, False, "_poll_loop"),
            (True, False, "_poll_loop"),
            (True, True, "_verification_idle_loop"),
        ):
            app = self.worker_fixture()
            app.safe_removal_worker = SimpleNamespace(
                _verification_mode=mode,
                _worker_task=SimpleNamespace(
                    done=lambda: done,
                    get_coro=lambda: SimpleNamespace(__name__=coroutine_name),
                ),
            )
            with self.subTest(mode=mode, done=done, coroutine=coroutine_name):
                with self.assertRaisesRegex(
                    runner.BootstrapRefused, "automatic_write_worker_detected"
                ):
                    runner.worker_standby_evidence(app)

    def test_changed_worker_inventory_requires_review(self):
        app = self.worker_fixture()
        app._local_background_workers = lambda: [("new_worker", None, None)]
        with self.assertRaisesRegex(
            runner.BootstrapRefused, "automatic_worker_inventory_changed"
        ):
            runner.worker_standby_evidence(app)

    def test_port_cannot_collide_with_database_or_live_chain(self):
        self.assertEqual(runner.requested_port("0"), 0)
        self.assertEqual(runner.requested_port("8767"), 8767)
        for port in ("5432", "8765", "8766", "80", "65536", "invalid"):
            with self.subTest(port=port):
                with self.assertRaises(argparse.ArgumentTypeError):
                    runner.requested_port(port)


class LifespanCompositionTest(unittest.TestCase):
    """Model FastAPI's closure contract without importing FastAPI or the app."""

    class DefaultContext:
        def __init__(self, *, startup=(), shutdown=()):
            self._router = SimpleNamespace(
                on_startup=list(startup), on_shutdown=list(shutdown)
            )

    @staticmethod
    def merge(original_context, nested_context):
        @asynccontextmanager
        async def merged(app):
            async with original_context(app):
                async with nested_context(app):
                    yield None

        return merged

    @staticmethod
    @asynccontextmanager
    async def canonical(app):
        raise AssertionError("guard must never execute a lifespan")
        yield None

    def validate(self, candidate):
        runner.validate_lifespan_composition(
            candidate,
            self.canonical,
            merge_context=self.merge,
            default_lifespan_type=self.DefaultContext,
        )

    def test_canonical_lifespan_survives_many_legitimate_router_wrappers(self):
        candidate = self.canonical
        for _ in range(30):
            nested = self.merge(self.DefaultContext(), self.DefaultContext())
            candidate = self.merge(candidate, nested)
        self.assertIsNot(candidate, self.canonical)
        self.validate(candidate)

    def test_unwrapped_canonical_is_accepted_without_execution(self):
        self.validate(self.canonical)

    def test_replacement_custom_lifespan_is_refused(self):
        @asynccontextmanager
        async def custom(app):
            yield None

        with self.assertRaisesRegex(
            runner.BootstrapRefused, "custom_lifespan_composition"
        ):
            self.validate(custom)
        with self.assertRaisesRegex(
            runner.BootstrapRefused, "custom_lifespan_composition"
        ):
            self.validate(self.merge(self.canonical, custom))

    def test_even_a_custom_wrapper_around_canonical_is_refused(self):
        @asynccontextmanager
        async def custom_wrapper(app):
            async with self.canonical(app):
                yield None

        with self.assertRaisesRegex(
            runner.BootstrapRefused, "custom_lifespan_composition"
        ):
            self.validate(custom_wrapper)

    def test_missing_or_duplicated_canonical_lifespan_is_refused(self):
        for candidate in (
            self.merge(self.DefaultContext(), self.DefaultContext()),
            self.merge(self.canonical, self.canonical),
        ):
            with self.assertRaisesRegex(
                runner.BootstrapRefused, "exactly_one_canonical_lifespan"
            ):
                self.validate(candidate)

    def test_default_router_startup_or_shutdown_hooks_are_not_silently_admitted(self):
        for context in (
            self.DefaultContext(startup=[lambda: None]),
            self.DefaultContext(shutdown=[lambda: None]),
        ):
            with self.assertRaisesRegex(
                runner.BootstrapRefused, "unexpected_default_lifespan_hooks"
            ):
                self.validate(self.merge(self.canonical, context))


if __name__ == "__main__":
    unittest.main()
