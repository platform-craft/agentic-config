"""Validate the Pi agent config with the standard library only."""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ENV_REF = "${PI_API_KEY}"
PROVIDER_NAME = "student"
ALLOWED_API = "openai-completions"
ALLOWED_TOP_KEYS = frozenset({"providers"})
ALLOWED_PROVIDER_KEYS = frozenset({"baseUrl", "apiKey", "api", "models"})
REQUIRED_MODEL_KEYS = frozenset({"id", "name"})
ALLOWED_MODEL_KEYS = frozenset({"id", "name", "maxTokens"})
EXPECTED_PROVIDERS = 1
EXPECTED_MODELS = 1
SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)(?:api[_-]?key|secret|token|password|passwd|pwd)\s*=",
)
OPAQUE_TOKEN_RE = re.compile(
    r"(?i)\b(?:sk-|ghp_|gho_|xox[baprs]-|AIza|AKIA)[A-Za-z0-9_-]",
)


@dataclass(frozen=True)
class ConfigResult:
    """The config problems found in one validation pass."""

    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Whether the config has no problem."""
        return not self.problems


@dataclass(frozen=True)
class LoadedJson:
    """One parsed JSON document, or the reason it could not be read."""

    document: object
    problem: str | None


def load_json(path: Path) -> LoadedJson:
    """Read one JSON file with explicit encoding and report read errors."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return LoadedJson(None, f"unreadable {path.name}: {exc.__class__.__name__}")
    try:
        return LoadedJson(json.loads(text), None)
    except json.JSONDecodeError as exc:
        return LoadedJson(None, f"invalid JSON in {path.name}: {exc.msg}")


def exact_keys(
    value: object,
    allowed: frozenset[str],
    label: str,
    required: frozenset[str] | None = None,
) -> list[str]:
    """Report missing and extra keys on one object."""
    if not isinstance(value, dict):
        return [f"{label} must be an object"]
    keys = set(value)
    needed = allowed if required is None else required
    missing = sorted(needed - keys)
    extra = sorted(str(key) for key in keys - allowed)
    problems: list[str] = []
    if missing:
        problems.append(f"{label} missing keys: {', '.join(missing)}")
    if extra:
        problems.append(f"{label} has extra keys: {', '.join(extra)}")
    return problems


def plain_literal(value: object, label: str) -> list[str]:
    """Report a value that is not a plain, non-secret string."""
    if not isinstance(value, str) or not value.strip():
        return [f"{label} must be a non-empty string"]
    if "${" in value or "}" in value or "$(" in value or "`" in value:
        return [f"{label} must be a plain literal without a reference or command"]
    if SECRET_ASSIGNMENT_RE.search(value) or OPAQUE_TOKEN_RE.search(value):
        return [f"{label} must not hold a secret value"]
    return []


def find_resolved_secrets(
    value: object,
    secret_value: str | None = None,
    label: str = "config",
) -> tuple[str, ...]:
    """Return paths that hold a resolved secret, never the secret value."""
    if isinstance(value, dict):
        found: list[str] = []
        for key, item in value.items():
            found.extend(find_resolved_secrets(item, secret_value, f"{label}.{key}"))
        return tuple(found)
    if isinstance(value, list):
        found = []
        for index, item in enumerate(value):
            found.extend(find_resolved_secrets(item, secret_value, f"{label}[{index}]"))
        return tuple(found)
    if not isinstance(value, str):
        return ()
    if secret_value and secret_value in value:
        return (label,)
    if SECRET_ASSIGNMENT_RE.search(value) or OPAQUE_TOKEN_RE.search(value):
        return (label,)
    return ()


def validate_settings_document(document: object) -> ConfigResult:
    """Require settings to be the empty object with no field at all."""
    if document != {}:
        return ConfigResult(("settings.json must be exactly {}",))
    return ConfigResult(())


def validate_model(model: object, label: str) -> list[str]:
    """Validate the one model entry of the one provider."""
    problems = exact_keys(model, ALLOWED_MODEL_KEYS, label, REQUIRED_MODEL_KEYS)
    if not isinstance(model, dict):
        return problems
    problems.extend(plain_literal(model.get("id"), f"{label}.id"))
    problems.extend(plain_literal(model.get("name"), f"{label}.name"))
    if "maxTokens" in model:
        max_tokens = model["maxTokens"]
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int):
            problems.append(f"{label}.maxTokens must be an integer")
        elif max_tokens < 1:
            problems.append(f"{label}.maxTokens must be at least 1")
    return problems


def validate_provider(name: object, provider: object) -> list[str]:
    """Validate one provider object against the documented schema."""
    label = f"providers.{name}"
    problems = exact_keys(provider, ALLOWED_PROVIDER_KEYS, label)
    if not isinstance(provider, dict):
        return problems
    problems.extend(plain_literal(provider.get("baseUrl"), f"{label}.baseUrl"))
    if provider.get("apiKey") != ENV_REF:
        problems.append(f"{label}.apiKey must be exactly {ENV_REF!r}")
    if provider.get("api") != ALLOWED_API:
        problems.append(f"{label}.api must be exactly {ALLOWED_API!r}")
    models = provider.get("models")
    if not isinstance(models, list) or len(models) != EXPECTED_MODELS:
        problems.append(f"{label}.models must hold exactly {EXPECTED_MODELS} object")
        return problems
    problems.extend(validate_model(models[0], f"{label}.models[0]"))
    return problems


def validate_models_document(
    document: object,
    secret_value: str | None = None,
) -> ConfigResult:
    """Validate the exact models schema, the one env reference and secret hygiene."""
    problems = exact_keys(document, ALLOWED_TOP_KEYS, "models.json")
    for path in find_resolved_secrets(document, secret_value):
        problems.append(f"{path} holds a resolved secret value")
    if not isinstance(document, dict):
        return ConfigResult(tuple(problems))
    providers = document.get("providers")
    if not isinstance(providers, dict):
        problems.append("providers must be an object")
        return ConfigResult(tuple(problems))
    if len(providers) != EXPECTED_PROVIDERS:
        problems.append(f"providers must hold exactly {EXPECTED_PROVIDERS} provider")
    for name, provider in providers.items():
        if name != PROVIDER_NAME:
            problems.append(f"unexpected provider {name!r}; expected {PROVIDER_NAME!r}")
        problems.extend(validate_provider(name, provider))
    return ConfigResult(tuple(problems))


def validate_config_files(
    settings_path: Path,
    models_path: Path,
    secret_value: str | None = None,
) -> ConfigResult:
    """Validate both config files, including any resolved secret passed in."""
    settings = load_json(settings_path)
    models = load_json(models_path)
    problems: list[str] = [
        loaded.problem for loaded in (settings, models) if loaded.problem is not None
    ]
    if settings.problem is None:
        problems.extend(validate_settings_document(settings.document).problems)
    if models.problem is None:
        problems.extend(
            validate_models_document(models.document, secret_value).problems,
        )
    return ConfigResult(tuple(problems))


def main(argv: list[str] | None = None) -> int:
    """Validate the agent config templates and print each problem."""
    parser = argparse.ArgumentParser(description=__doc__)
    default_dir = Path(__file__).resolve().parent / "agent"
    parser.add_argument("--agent-dir", type=Path, default=default_dir)
    args = parser.parse_args(argv)
    result = validate_config_files(
        args.agent_dir / "settings.json",
        args.agent_dir / "models.json",
    )
    for problem in result.problems:
        print(problem)
    status = "ok" if result.ok else f"{len(result.problems)} problem(s)"
    print(f"pi config: {status}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
