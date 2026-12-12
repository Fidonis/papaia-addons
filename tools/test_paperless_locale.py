"""Language and file name settings of the paperless add-on; run with
`python -m unittest discover -s tools`.

German-ready values are offered, never forced: the compose file sets neither the file
name format nor the OCR language, so an existing .env decides, and the file name format
stays opt-in because setting it moves every stored file.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
ADDON = REPO_ROOT / "paperless"


class Locale(unittest.TestCase):
    def setUp(self) -> None:
        compose = yaml.safe_load((ADDON / "docker-compose.yml").read_text(encoding="utf-8"))
        self.environment = compose["services"]["paperless"]["environment"]
        manifest = yaml.safe_load((ADDON / "papaia-app.yaml").read_text(encoding="utf-8"))
        self.prompts = manifest["env_prompts"]

    def test_the_compose_file_leaves_both_to_the_env(self) -> None:
        for key in ("PAPERLESS_OCR_LANGUAGE", "PAPERLESS_FILENAME_FORMAT",
                    "PAPERLESS_FILENAME_FORMAT_REMOVE_NONE"):
            self.assertNotIn(key, self.environment)

    def test_ocr_offers_german_and_english(self) -> None:
        self.assertEqual(self.prompts["PAPERLESS_OCR_LANGUAGE"]["default"], "deu+eng")

    def test_a_new_env_starts_with_german_and_english(self) -> None:
        """The core seeds the .env from .env.example and asks only for CHANGE_ME values,
        so the prompt's default reaches a new installation through the example file."""
        example = (ADDON / ".env.example").read_text(encoding="utf-8").splitlines()
        self.assertIn("PAPERLESS_OCR_LANGUAGE=deu+eng", example)

    def test_the_file_name_format_is_listed_without_a_default(self) -> None:
        for key in ("PAPERLESS_FILENAME_FORMAT", "PAPERLESS_FILENAME_FORMAT_REMOVE_NONE"):
            with self.subTest(key=key):
                self.assertIn("hint", self.prompts[key])
                self.assertNotIn("default", self.prompts[key])
        self.assertIn("document_renamer", self.prompts["PAPERLESS_FILENAME_FORMAT"]["hint"])

    def test_the_readme_explains_the_renamer(self) -> None:
        readme = (ADDON / "README.md").read_text(encoding="utf-8")
        section = readme[readme.index("## Language and file names"):readme.index("## Mail")]
        self.assertIn("document_renamer", section)


if __name__ == "__main__":
    unittest.main()
