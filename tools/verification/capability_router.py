"""CSVG capability declaration and deterministic verification planning.

This module is deliberately standard-library-only.  It computes a plan before
any verifier may inspect configuration, environment files, tools, or network
targets.  It does not execute the plan.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import re
from typing import Iterable


AUTHORITY_ID = "CSVG-2026-09-04-v1"

FIXED_CAPABILITIES = (
    "local:database",
    "local:baseline-replay",
    "local:backend-runtime",
    "external:supabase",
    "external:stripe",
    "external:fly",
    "external:remote-database",
    "production:read-evidence",
    "production:mutation",
    "release:verification",
    "deployment:execute",
)

EXTERNAL_CAPABILITY_CLASSES = (
    "mcp",
    "external:supabase",
    "external:stripe",
    "external:fly",
    "external:remote-database",
    "external:provider",
    "production:read-evidence",
    "production:mutation",
    "release:verification",
    "deployment:execute",
)

DETERMINISTIC_STEPS = (
    "deterministic:shell-syntax",
    "deterministic:python-compile",
    "deterministic:ruff",
    "deterministic:structured-file-parse",
    "deterministic:capability-router-tests",
    "deterministic:baseline-slot-check",
    "deterministic:backend-tests",
)

RELEASE_CAPABILITIES = (
    "local:backend-runtime",
    "external:supabase",
    "external:stripe",
    "external:fly",
    "external:remote-database",
    "production:read-evidence",
    "release:verification",
)

DEPLOYMENT_CAPABILITIES = (*RELEASE_CAPABILITIES, "deployment:execute")

SUPPORTED_PROFILES = (
    "deterministic-local",
    "capability",
    "release",
    "deployment",
)

DETERMINISTIC_LOCAL_CAPABILITIES = (
    "local:database",
    "local:baseline-replay",
    "local:backend-runtime",
)

_DYNAMIC_CAPABILITY_RE = re.compile(
    r"^(?:mcp|external:provider):[a-z0-9][a-z0-9._-]{0,63}$"
)


class CapabilityDeclarationError(ValueError):
    """The explicit task capability declaration is invalid."""


def _capability_class(capability: str) -> str:
    if capability.startswith("mcp:"):
        return "mcp"
    if capability.startswith("external:provider:"):
        return "external:provider"
    return capability


def is_known_capability(capability: str) -> bool:
    return capability in FIXED_CAPABILITIES or bool(
        _DYNAMIC_CAPABILITY_RE.fullmatch(capability)
    )


def validate_capabilities(values: Iterable[str]) -> tuple[str, ...]:
    capabilities = tuple(values)
    if any(not isinstance(item, str) or not item for item in capabilities):
        raise CapabilityDeclarationError("malformed capability declaration")
    duplicates = sorted({item for item in capabilities if capabilities.count(item) > 1})
    if duplicates:
        raise CapabilityDeclarationError(
            "duplicate capability declaration: " + ",".join(duplicates)
        )
    unknown = sorted(item for item in capabilities if not is_known_capability(item))
    if unknown:
        raise CapabilityDeclarationError(
            "unknown capability declaration: " + ",".join(unknown)
        )
    return capabilities


def parse_capability_csv(raw: str) -> tuple[str, ...]:
    if raw == "":
        return ()
    values = tuple(part.strip() for part in raw.split(","))
    if any(not part for part in values):
        raise CapabilityDeclarationError("malformed capability declaration")
    return validate_capabilities(values)


@dataclass(frozen=True)
class VerificationPlan:
    authority_id: str
    profile: str
    required_capabilities: tuple[str, ...]
    steps: tuple[str, ...]
    capability_states: dict[str, str]

    def as_dict(self) -> dict[str, object]:
        return {
            "authority_id": self.authority_id,
            "profile": self.profile,
            "required_capabilities": list(self.required_capabilities),
            "steps": list(self.steps),
            "capability_states": dict(sorted(self.capability_states.items())),
        }


def build_plan(
    *,
    profile: str,
    required_capabilities: Iterable[str],
) -> VerificationPlan:
    if profile not in SUPPORTED_PROFILES:
        raise CapabilityDeclarationError(f"unknown verification profile: {profile}")

    declared = validate_capabilities(required_capabilities)
    if profile == "deterministic-local" and any(
        _capability_class(capability) in EXTERNAL_CAPABILITY_CLASSES
        for capability in declared
    ):
        raise CapabilityDeclarationError(
            "contradictory deterministic-local profile and external capability"
        )

    expanded = list(declared)
    if profile == "deterministic-local":
        for capability in DETERMINISTIC_LOCAL_CAPABILITIES:
            if capability not in expanded:
                expanded.append(capability)
    if "local:backend-runtime" in expanded and "local:database" not in expanded:
        expanded.insert(0, "local:database")
    if "local:baseline-replay" in expanded and "local:database" not in expanded:
        expanded.insert(0, "local:database")
    profile_capabilities: tuple[str, ...] = ()
    if profile == "release":
        profile_capabilities = RELEASE_CAPABILITIES
    elif profile == "deployment":
        profile_capabilities = DEPLOYMENT_CAPABILITIES
    for capability in profile_capabilities:
        if capability not in expanded:
            expanded.append(capability)

    states = {name: "NOT_REQUIRED" for name in EXTERNAL_CAPABILITY_CLASSES}
    for capability in expanded:
        cap_class = _capability_class(capability)
        if cap_class in states:
            states[cap_class] = "REQUIRED"
        states[capability] = "REQUIRED"

    steps = list(DETERMINISTIC_STEPS)
    for capability in expanded:
        if capability not in steps:
            steps.append(capability)

    return VerificationPlan(
        authority_id=AUTHORITY_ID,
        profile=profile,
        required_capabilities=tuple(expanded),
        steps=tuple(steps),
        capability_states=states,
    )


def _render_lines(plan: VerificationPlan) -> str:
    lines = [
        f"AUTHORITY\t{plan.authority_id}",
        f"PROFILE\t{plan.profile}",
    ]
    lines.extend(f"CAPABILITY\t{item}" for item in plan.required_capabilities)
    lines.extend(f"STEP\t{item}" for item in plan.steps)
    lines.extend(
        f"STATUS\t{name}\t{state}"
        for name, state in sorted(plan.capability_states.items())
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile", choices=SUPPORTED_PROFILES, default="deterministic-local"
    )
    parser.add_argument("--require-capability", action="append", default=[])
    parser.add_argument("--format", choices=("json", "lines"), default="json")
    args = parser.parse_args(argv)
    try:
        plan = build_plan(
            profile=args.profile,
            required_capabilities=tuple(args.require_capability),
        )
    except CapabilityDeclarationError as exc:
        parser.error(str(exc))
    if args.format == "lines":
        print(_render_lines(plan), end="")
    else:
        print(json.dumps(plan.as_dict(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
