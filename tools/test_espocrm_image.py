"""Checks of the pinned security updates of the EspoCRM image (espocrm/image).

The same rules as for the MediaWiki image (tools/test_mediawiki_image.py), on
espocrm/image/Dockerfile and its vendor.lock: every Debian package and PHP library is
raised to one exact version, names its advisory in a comment line, and PHP archives are
checked against a checksum. The built image is checked by espocrm/tests/image_contents.sh.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_mediawiki_image as rules

REPO_ROOT = Path(__file__).resolve().parent.parent
IMAGE = REPO_ROOT / "espocrm" / "image"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "espocrm-image.yml"


class EspoCrmImage(unittest.TestCase):
    def setUp(self) -> None:
        self.text = (IMAGE / "Dockerfile").read_text(encoding="utf-8")
        self.packages = json.loads((IMAGE / "vendor.lock").read_text(encoding="utf-8"))["packages"]

    def test_debian_pins_are_exact_and_name_their_advisory(self) -> None:
        pins = rules.security_upgrades(self.text)
        if pins is None:
            self.skipTest(f"{rules.ARG_NAME} is not set: the base digest carries every fix")
        self.assertTrue(pins)
        documented = rules.advisory_lines(self.text)
        self.assertEqual({name: [version] for name, version in pins}, documented)
        self.assertEqual(len(pins), len(documented), "package pinned twice")
        for name, version in pins:
            with self.subTest(package=name):
                self.assertRegex(name, rules.PACKAGE)
                self.assertRegex(version, rules.VERSION)

    def test_no_blanket_upgrade_and_signature_checks_stay_on(self) -> None:
        code = "\n".join(x for x in self.text.splitlines() if not x.lstrip().startswith("#"))
        self.assertIsNone(rules.BLANKET_UPGRADE.search(code))
        self.assertIsNone(rules.INSECURE_APT.search(code))

    def test_vendor_pins_are_exact_checksummed_and_documented(self) -> None:
        documented = {n: [v for v, _ in lines] for n, lines in rules.core_vendor_lines(self.text).items()}
        self.assertEqual({p["name"]: [p["version"]] for p in self.packages}, documented)
        for package in self.packages:
            with self.subTest(package=package["name"]):
                dist = package["dist"]
                self.assertRegex(package["name"], rules.COMPOSER_PACKAGE)
                self.assertRegex(package["version"], rules.STABLE_VERSION)
                self.assertEqual(dist["type"], "zip")
                self.assertRegex(dist["reference"], rules.SHA)
                self.assertRegex(dist["shasum"], rules.SHA)
                self.assertTrue(dist["url"].startswith("https://"))
                self.assertTrue(dist["url"].endswith(dist["reference"]))
                # Without a source, Composer cannot fall back to an unchecked checkout.
                for key in ("source", "scripts", "extra"):
                    self.assertNotIn(key, package)

    def test_composer_files_belong_to_the_base_release(self) -> None:
        release = re.search(r"^FROM docker\.io/espocrm/espocrm:([0-9.]+)-apache@sha256:[0-9a-f]{64}$",
                            self.text, re.MULTILINE)
        self.assertIsNotNone(release)
        self.assertIn(f"(tag {release.group(1)})", self.text)
        self.assertEqual(len(re.findall(
            r"base=https://raw\.githubusercontent\.com/espocrm/espocrm/[0-9a-f]{40} ", self.text)), 1)
        fetched = re.findall(r'curl -fsSLO "\$base/(composer\.\w+)"', self.text)
        checked = re.findall(r"^ +[0-9a-f]{64} (composer\.\w+)", self.text, re.MULTILINE)
        self.assertEqual(sorted(fetched), ["composer.json", "composer.lock"])
        self.assertEqual(sorted(checked), sorted(fetched))
        self.assertIn("&& sha256sum -c SHA256SUMS\n", self.text)

    def test_the_published_host_drops_every_spelling_of_the_token_header(self) -> None:
        conf = (IMAGE / "papaia-published.conf").read_text(encoding="utf-8")
        dropped = re.findall(r"^RequestHeader unset (\S+) early$", conf, re.MULTILINE)
        wanted = [f"{p}X{a}Oidc{b}Token" for p in ("", "HTTP-", "HTTP_") for a in "-_" for b in "-_"]
        self.assertEqual(sorted(dropped), sorted(wanted))

    def test_the_source_offer_names_what_is_built(self) -> None:
        base = re.search(r"^FROM docker\.io/espocrm/espocrm:([0-9.]+)-apache@", self.text, re.MULTILINE)
        module = re.search(r"^ARG OIDC_BEARER_REF=([0-9a-f]{40})$", self.text, re.MULTILINE)
        self.assertTrue(base and module)
        # The page the links lead to: no other version, no other commit.
        page = (IMAGE / "README.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"\b\d+\.\d+\.\d+\b", page)), {base[1]})
        self.assertIn(f"https://github.com/espocrm/espocrm/tree/{base[1]})", page)
        self.assertEqual(re.findall(r"espocrm-oidc-bearer/tree/([0-9a-f]+)", page), [module[1]])
        self.assertIn(f"`{module[1][:7]}`", page)
        # Link and text carry no version of their own; the build fills them in and
        # tests/image_contents.sh compares them with the built image.
        for name in ("about-source.md", "PapaiaSource/footer-link.js"):
            with self.subTest(file=name):
                text = (IMAGE / name).read_text(encoding="utf-8")
                self.assertEqual(text.count("@RECIPE_URL@"), 1)
                self.assertNotRegex(text, r"\d+\.\d+\.\d+|/tree/(main|[0-9a-f]{7,40}|v?\d)")
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(workflow.count("docker/build-push-action@"),
                         workflow.count("build-args: RECIPE_REF=${{ github.sha }}\n"))

    def test_the_image_job_checks_the_built_contents(self) -> None:
        self.assertIn('run: espocrm/tests/image_contents.sh "$IMAGE:$TAG"', WORKFLOW.read_text(encoding="utf-8"))

    def test_the_image_job_signs_people_in(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("ESPOCRM_LIVE_IMAGE: ${{ env.IMAGE }}:${{ needs.check.outputs.tag }}\n", workflow)
        self.assertIn("unittest discover -v -s tools -p test_espocrm_signin_live.py\n", workflow)
        # A change of the test, of what it starts or of the provisioning runs the workflow.
        for path in ("espocrm/runtime/**", "tools/espocrm_live.py", "tools/oidc_provider.py",
                     "tools/test_espocrm_signin_live.py"):
            self.assertEqual(workflow.count(f"      - '{path}'\n"), 2, path)


if __name__ == "__main__":
    unittest.main()
