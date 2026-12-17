from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOWS = (
    REPOSITORY_ROOT / ".github" / "workflows" / "backend-ci.yml",
    REPOSITORY_ROOT / ".github" / "workflows" / "flutter.yml",
    REPOSITORY_ROOT / ".github" / "workflows" / "backend-coverage.yml",
)
LOCAL_TEST_DATABASE_URL = (
    "postgresql://postgres:postgres@127.0.0.1:5432/aveli_test"
)


def _workflow_source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_backend_and_flutter_ci_share_local_environment_authority() -> None:
    for workflow in CI_WORKFLOWS:
        source = _workflow_source(workflow)

        assert "      APP_ENV: local\n" in source
        assert "      MCP_MODE: local\n" not in source
        assert "      AVELI_SETTINGS_ENV_FILE_PROFILE: disabled\n" in source
        assert "      AVELI_REQUIRES_CAPABILITIES: ''\n" in source
        if workflow.name == "flutter.yml":
            assert "POSTGRES_DB" not in source
            assert "DATABASE_URL" not in source
            continue
        assert "          POSTGRES_DB: aveli_test\n" in source
        assert 'pg_isready -U postgres -d aveli_test' in source
        assert f"      DATABASE_URL: {LOCAL_TEST_DATABASE_URL}\n" in source
        assert f"      SUPABASE_DB_URL: {LOCAL_TEST_DATABASE_URL}\n" in source
        assert (
            f"      AVELI_TEST_DATABASE_URL: {LOCAL_TEST_DATABASE_URL}\n" in source
        )


def test_ci_environment_authority_has_no_legacy_drift() -> None:
    for workflow in CI_WORKFLOWS:
        source = _workflow_source(workflow)

        assert "APP_ENV: ci" not in source
        assert "@localhost:5432/postgres" not in source
