"""Private release manifests are intentionally unavailable in this source profile."""


class ReleaseArtifactPreflightError(RuntimeError):
    pass


def verify_release_artifact(*args, **kwargs):
    raise ReleaseArtifactPreflightError("Private release operations are unsupported")


resolve_authorized_release = verify_release_artifact
verify_dipl_b184_artifact = verify_release_artifact

if __name__ == "__main__":
    raise SystemExit("Private release operations are unsupported")
