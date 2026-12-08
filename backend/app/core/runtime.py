from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeProfile:
    """Extensible runtime definition so additional languages can plug in cleanly."""

    id: str
    display_name: str
    language: str
    test_runner: str
    enabled: bool = True


# v1 supports Python 3.11 + pytest; additional runtimes (JS/TS, Java, C++)
# can be registered here in future phases without modifying core DB schemas.
RUNTIME_REGISTRY: dict[str, RuntimeProfile] = {
    "python-3.11": RuntimeProfile(
        id="python-3.11",
        display_name="Python 3.11 (pytest)",
        language="python",
        test_runner="pytest",
        enabled=True,
    ),
}


def get_enabled_runtimes() -> list[RuntimeProfile]:
    """Return all currently enabled runtime profiles."""
    return [profile for profile in RUNTIME_REGISTRY.values() if profile.enabled]


def is_supported_runtime(runtime_id: str) -> bool:
    """Return True if runtime_id maps to an enabled runtime profile."""
    profile = RUNTIME_REGISTRY.get(runtime_id)
    return profile is not None and profile.enabled
