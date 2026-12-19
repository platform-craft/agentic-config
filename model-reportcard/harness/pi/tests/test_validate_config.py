"""Tests for the Pi agent config validator."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from validate_config import (
    ENV_REF,
    find_resolved_secrets,
    validate_config_files,
    validate_models_document,
    validate_settings_document,
)

AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"
SAMPLE_VALUE = "sk-live-abcdefghijklmnop"
VALID_MODELS: dict[str, object] = {
    "providers": {
        "student": {
            "baseUrl": "https://inference.example.invalid/v1",
            "apiKey": ENV_REF,
            "api": "openai-completions",
            "models": [{"id": "student-model", "name": "student"}],
        },
    },
}


class SettingsTest(unittest.TestCase):
    """The settings document must be the empty object."""

    def test_accepts_empty_settings(self) -> None:
        """An empty object passes."""
        self.assertTrue(validate_settings_document({}).ok)

    def test_rejects_any_field(self) -> None:
        """One added field fails."""
        self.assertFalse(validate_settings_document({"defaultTools": []}).ok)

    def test_rejects_non_object(self) -> None:
        """A list fails."""
        self.assertFalse(validate_settings_document([]).ok)


class ModelsTest(unittest.TestCase):
    """The models document must match the exact documented schema."""

    def test_accepts_documented_template(self) -> None:
        """One provider, one model and one env reference pass."""
        self.assertTrue(validate_models_document(VALID_MODELS).ok)

    def test_rejects_extra_top_level_field(self) -> None:
        """An added schema field fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["$schema"] = "https://pi.dev/schemas/models.schema.json"
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_extra_provider_field(self) -> None:
        """An added provider field fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["headers"] = {}
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_extra_model_field(self) -> None:
        """An added model field fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["reasoning"] = True
        self.assertFalse(validate_models_document(document).ok)

    def test_accepts_optional_max_tokens(self) -> None:
        """A positive integer token limit passes."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["maxTokens"] = 32768
        self.assertTrue(validate_models_document(document).ok)

    def test_rejects_bool_max_tokens(self) -> None:
        """A boolean is not an integer token limit."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["maxTokens"] = True
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_zero_max_tokens(self) -> None:
        """Zero is below the minimum token limit."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["maxTokens"] = 0
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_negative_max_tokens(self) -> None:
        """A negative value is below the minimum token limit."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["maxTokens"] = -1
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_string_max_tokens(self) -> None:
        """A numeric string is not an integer token limit."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["maxTokens"] = "32768"
        self.assertFalse(validate_models_document(document).ok)

    def test_still_requires_name(self) -> None:
        """An optional token limit does not relax the required name."""
        document = copy.deepcopy(VALID_MODELS)
        del document["providers"]["student"]["models"][0]["name"]
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_two_providers(self) -> None:
        """A second provider fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["other"] = copy.deepcopy(document["providers"]["student"])
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_two_models(self) -> None:
        """A second model fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"].append(
            {"id": "other", "name": "other"},
        )
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_wrong_environment_name(self) -> None:
        """An interpolation other than the documented one fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["apiKey"] = "${OTHER_KEY}"
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_command_form(self) -> None:
        """A leading command fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["apiKey"] = "!security find-key"
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_resolved_key(self) -> None:
        """A resolved key in place of the env reference fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["apiKey"] = SAMPLE_VALUE
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_secret_in_base_url(self) -> None:
        """A secret-looking base URL fails."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["baseUrl"] = f"https://{SAMPLE_VALUE}@host/v1"
        self.assertFalse(validate_models_document(document).ok)

    def test_rejects_known_secret_value_anywhere(self) -> None:
        """A known resolved value fails wherever it appears."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["id"] = SAMPLE_VALUE
        result = validate_models_document(document, SAMPLE_VALUE)
        self.assertFalse(result.ok)
        self.assertTrue(
            any("resolved secret value" in problem for problem in result.problems),
        )

    def test_reports_paths_without_values(self) -> None:
        """Secret findings name a path and never carry the value."""
        document = copy.deepcopy(VALID_MODELS)
        document["providers"]["student"]["models"][0]["id"] = SAMPLE_VALUE
        paths = find_resolved_secrets(document, SAMPLE_VALUE)
        self.assertEqual(paths, ("config.providers.student.models[0].id",))
        self.assertTrue(all(SAMPLE_VALUE not in path for path in paths))


class ConfigFilesTest(unittest.TestCase):
    """The file-level entry point reads both documents from disk."""

    def test_accepts_checked_in_templates(self) -> None:
        """The checked-in settings and models templates pass."""
        result = validate_config_files(
            AGENT_DIR / "settings.json",
            AGENT_DIR / "models.json",
        )
        self.assertTrue(result.ok, result.problems)

    def test_checked_in_template_carries_max_tokens(self) -> None:
        """The checked-in model template sets the documented token limit."""
        text = (AGENT_DIR / "models.json").read_text(encoding="utf-8")
        model = json.loads(text)["providers"]["student"]["models"][0]
        self.assertEqual(model["maxTokens"], 32768)

    def test_rejects_bad_settings_file(self) -> None:
        """A settings file with a field fails."""
        with tempfile.TemporaryDirectory() as temp:
            settings = Path(temp) / "settings.json"
            models = Path(temp) / "models.json"
            settings.write_text('{"defaultTools": []}\n', encoding="utf-8")
            models.write_text(
                (AGENT_DIR / "models.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            result = validate_config_files(settings, models)
        self.assertFalse(result.ok)

    def test_rejects_invalid_json(self) -> None:
        """An unparseable file fails with a problem, not an exception."""
        with tempfile.TemporaryDirectory() as temp:
            settings = Path(temp) / "settings.json"
            models = Path(temp) / "models.json"
            settings.write_text("{\n", encoding="utf-8")
            models.write_text(
                (AGENT_DIR / "models.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            result = validate_config_files(settings, models)
        self.assertFalse(result.ok)


if __name__ == "__main__":
    unittest.main()
