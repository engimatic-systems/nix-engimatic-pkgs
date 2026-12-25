import base64
import importlib.util
import io
import json
import os
import subprocess
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "updates", Path(__file__).resolve().parents[1] / "scripts/update_releases.py")
updates = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updates)

DIGEST = "ab" * 32
HASH = "sha256-" + base64.b64encode(bytes.fromhex(DIGEST)).decode()
OLD = {"version": "1.0.0", "hash": HASH}
NEW = {"version": "1.1.0", "hash": HASH}
PROPOSAL = {"package": "pi", "previous": OLD, "selected": NEW}
AGY_DIGEST = "ab" * 64
AGY_HASH = "sha512-" + base64.b64encode(bytes.fromhex(AGY_DIGEST)).decode()
AGY_ROOT = "https://storage.googleapis.com/antigravity-public/antigravity-cli"


def agy_pin(version):
    return {"version": version, "hash": AGY_HASH,
            "url": f"{AGY_ROOT}/{version}-123456/linux-x64/cli_linux_x64.tar.gz"}


def agy_manifest(version="1.1.0"):
    asset = {"url": agy_pin(version)["url"], "sha512": AGY_DIGEST}
    return {"version": version, "platforms": {"linux-x64": asset}}


class AntigravityDiscoveryTests(unittest.TestCase):
    def test_resolves_marker_and_verifies_linux_archive(self):
        self.assertIn("antigravity-cli", updates.ALL_PACKAGES)
        previous, selected = agy_pin("1.0.0"), agy_pin("1.1.0")
        with (patch.object(updates, "read_pin", return_value=previous),
              patch.object(updates, "fetch_metadata",
                           side_effect=[b"1.1.0\n", json.dumps(agy_manifest()).encode()]) as fetch,
              patch.object(updates, "download_digest", return_value=AGY_DIGEST) as verify):
            result = updates.inspect(["antigravity-cli"])
        self.assertEqual([call.args[0] for call in fetch.call_args_list],
                         [f"{AGY_ROOT}/latest", f"{AGY_ROOT}/1.1.0/manifest.json"])
        verify.assert_called_once_with(selected["url"], "sha512")
        self.assertEqual(result, [{"package": "antigravity-cli", "previous": previous,
                                   "selected": selected}])

    def test_marker_must_be_stable_and_agree_with_manifest(self):
        for marker, error in [(b"1.1.0-rc1", "stable"), (b"1.2.0", "disagrees")]:
            with (self.subTest(marker=marker), self.assertRaisesRegex(ValueError, error),
                  patch.object(updates, "fetch_metadata", side_effect=[marker, json.dumps(agy_manifest())])):
                updates.fetch_manifest("antigravity-cli")

    def test_rejects_invalid_metadata_before_download(self):
        url = agy_pin("1.1.0")["url"]
        cases = [agy_manifest("0.9.0"), {"version": "1.1.0", "platforms": {}}]
        for update in [{"url": url.replace("linux-x64", "linux-arm")},
                       {"url": url.replace("1.1.0", "1.2.0")},
                       {"url": url.replace("123456", "../other")},
                       {"url": url + "?mirror=1"}, {"sha512": DIGEST}, {"sha512": None}]:
            manifest = agy_manifest()
            manifest["platforms"]["linux-x64"].update(update)
            cases.append(manifest)
        for manifest in cases:
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                updates.candidate("antigravity-cli", agy_pin("1.0.0"), manifest,
                                  lambda _: self.fail("unexpected download"))

    def test_same_version_requires_identical_hash_and_url(self):
        pin = agy_pin("1.1.0")
        verify = Mock(return_value=AGY_DIGEST)
        self.assertIsNone(updates.candidate("antigravity-cli", pin, agy_manifest(), verify))
        verify.assert_called_once_with(pin["url"])
        with self.assertRaisesRegex(ValueError, "does not match"):
            updates.candidate("antigravity-cli", pin, agy_manifest(), lambda _: "cd" * 64)
        changed = agy_manifest()
        changed["platforms"]["linux-x64"]["sha512"] = "cd" * 64
        with self.assertRaisesRegex(ValueError, "archive changed"):
            updates.candidate("antigravity-cli", pin, changed, lambda _: "cd" * 64)
        rebuilt = {**pin, "url": pin["url"].replace("123456", "789")}
        with self.assertRaisesRegex(ValueError, "metadata changed"):
            updates.candidate("antigravity-cli", rebuilt, agy_manifest(), verify)


def release(package="pi", version="1.1.0"):
    repo, prefix, asset = updates.PACKAGES[package]
    notes, url = updates.release_urls(package, version)
    return {"tag_name": prefix + version, "draft": False, "prerelease": False,
            "html_url": notes, "assets": [{"name": asset,
            "browser_download_url": url, "digest": "sha256:" + DIGEST}]}


def herdr_manifest(package, version, core_min="1.0.0"):
    channel = package.removeprefix("herdr-")
    manifest = {
        "version": version,
        "targets": {
            "linux-aarch64": {"url": "https://example.org/other-target", "sha256": DIGEST},
            "linux-x86_64": {
                "url": f"https://releases.herdr.dev/{channel}/{version}/{package}-linux-x86_64.tar.gz",
                "sha256": DIGEST,
            },
        },
    }
    if package == "herdr-app":
        manifest["core_min"] = core_min
    return manifest


class HerdrDiscoveryTests(unittest.TestCase):
    def test_independent_channels_and_core_prerequisite_use_current_pin(self):
        app = {"version": "1.1.0", "hash": HASH, "core_min": "2.0.1"}
        core = {"version": "2.0.1", "hash": HASH}
        pins = {"herdr-app": {**OLD, "core_min": "0.9.0"}, "herdr-core": OLD}
        manifest = {
            "herdr-app": herdr_manifest("herdr-app", app["version"], app["core_min"]),
            "herdr-core": herdr_manifest("herdr-core", core["version"]),
        }
        with (patch.object(updates, "read_pin", side_effect=pins.__getitem__),
              patch.object(updates, "fetch_manifest", side_effect=manifest.__getitem__),
              patch.object(updates, "download_digest", return_value=DIGEST),
              patch("sys.stderr", new_callable=io.StringIO) as log):
            proposals = updates.inspect(["herdr-core", "herdr-app"])
        self.assertEqual(proposals, [
            {"package": "herdr-core", "previous": OLD, "selected": core},
            {"package": "herdr-app", "previous": pins["herdr-app"], "selected": app},
        ])
        self.assertIn("Update the core pin first (currently 1.0.0)", log.getvalue())

    def test_identical_pins_still_download_and_verify(self):
        for package in updates.HERDR_MANIFESTS:
            with self.subTest(package=package):
                pin = {**NEW, "core_min": "1.0.0"} if package == "herdr-app" else NEW
                manifest = herdr_manifest(package, NEW["version"])
                verify = Mock(return_value=DIGEST)
                self.assertIsNone(updates.candidate(package, pin, manifest, verify))
                verify.assert_called_once_with(manifest["targets"]["linux-x86_64"]["url"])

    def test_bad_manifest_fields_rejected_before_download(self):
        package = "herdr-app"
        pin = {**OLD, "core_min": "1.0.0"}
        wrong_target = herdr_manifest(package, "1.1.0")
        del wrong_target["targets"]["linux-x86_64"]
        wrong_url = herdr_manifest(package, "1.1.0")
        wrong_url["targets"]["linux-x86_64"]["url"] += "?mirror=1"
        bad_digest = herdr_manifest(package, "1.1.0")
        bad_digest["targets"]["linux-x86_64"]["sha256"] = "sha256:" + DIGEST
        for manifest, error in [
            (wrong_target, "linux-x86_64"),
            (wrong_url, "archive URL"),
            (bad_digest, "SHA-256"),
            (herdr_manifest(package, "1.1.0", "1.0.0-rc.1"), "stable"),
            (herdr_manifest(package, "0.9.0"), "downgrade"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                updates.candidate(package, pin, manifest, lambda _: self.fail("unexpected download"))

    def test_archive_changes_and_digest_mismatches_fail(self):
        package = "herdr-core"
        manifest = herdr_manifest(package, NEW["version"])
        with self.assertRaisesRegex(ValueError, "does not match"):
            updates.candidate(package, OLD, manifest, lambda _: "cd" * 32)
        manifest["targets"]["linux-x86_64"]["sha256"] = "cd" * 32
        with self.assertRaisesRegex(ValueError, "archive changed"):
            updates.candidate(package, NEW, manifest, lambda _: "cd" * 32)

    def test_minimum_change_for_same_app_version_requires_investigation(self):
        pin = {**NEW, "core_min": "1.0.0"}
        manifest = herdr_manifest("herdr-app", NEW["version"], "1.0.1")
        with self.assertRaisesRegex(ValueError, "metadata changed"):
            updates.candidate("herdr-app", pin, manifest, lambda _: DIGEST)


class DiscoveryTests(unittest.TestCase):
    def test_each_package_proposes_only_validated_metadata(self):
        for package in updates.PACKAGES:
            result = updates.candidate(package, OLD, release(package), lambda url: DIGEST)
            self.assertEqual(result, {**PROPOSAL, "package": package})

    def test_same_release_is_noop_but_still_downloads_and_checks(self):
        calls = []
        self.assertIsNone(updates.candidate("pi", NEW, release(),
                          lambda url: calls.append(url) or DIGEST))
        self.assertEqual(len(calls), 1)

    def test_changed_selected_archive_and_mismatched_digest_fail(self):
        with self.assertRaisesRegex(ValueError, "does not match"):
            updates.candidate("pi", OLD, release(), lambda url: "cd" * 32)
        changed = {**NEW, "hash": "sha256-" + base64.b64encode(b"x" * 32).decode()}
        with self.assertRaisesRegex(ValueError, "archive changed"):
            updates.candidate("pi", changed, release(), lambda url: DIGEST)

    def test_unexpected_release_metadata_fails_before_download(self):
        cases = []
        for field in ("draft", "prerelease"):
            item = release()
            item[field] = True
            cases.append(item)
        for version in ("1.1.0-rc.1", "$(touch /tmp/no)", "01.1.0"):
            item = release()
            item["tag_name"] = "v" + version
            cases.append(item)
        item = release()
        item["assets"] = []
        cases.append(item)
        item = release()
        item["assets"] *= 2
        cases.append(item)
        for field, value in (("browser_download_url", "https://example.org/asset"),
                             ("digest", None), ("digest", "sha256:bad")):
            item = release()
            item["assets"][0][field] = value
            cases.append(item)
        item = release()
        item["html_url"] = "https://example.org/release"
        cases.append(item)
        cases.append(release(version="0.9.0"))
        for item in cases:
            with self.subTest(item=item), self.assertRaises(ValueError):
                updates.candidate("pi", OLD, item,
                                  lambda url: self.fail("must reject before downloading"))

    def test_privileged_input_rejects_paths_extra_fields_and_invalid_hashes(self):
        cases = [{**PROPOSAL, "package": "../../workflow"},
                 {**PROPOSAL, "command": "run me"},
                 {**PROPOSAL, "selected": OLD},
                 {**PROPOSAL, "selected": {**NEW, "hash": "sha256-YQ=="}},
                 {**PROPOSAL, "selected": {**NEW, "url": "https://example.org"}}]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                updates.validate_candidate(value)


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.repo = "engimatic-systems/nix-engimatic-pkgs"
        self.pulls = [[]]
        self.base_sha = "trusted"
        self.colliding_branch = False
        self.responses = {
            "": {"default_branch": "main"},
            "/contents/releases/pi.json?ref=trusted": {
                "type": "file", "encoding": "base64", "sha": "file-sha",
                "content": base64.b64encode(json.dumps(OLD).encode()).decode(),
            },
        }
        mocks = [
            patch.dict(os.environ, {"GITHUB_REPOSITORY": self.repo,
                       "GITHUB_EVENT_NAME": "schedule", "GITHUB_SHA": "trusted"}),
            patch.object(updates, "api", side_effect=self.respond),
        ]
        for mock in mocks:
            self.api = mock.start()
            self.addCleanup(mock.stop)

    def respond(self, endpoint, method="GET", payload=None, paginate=False):
        path = endpoint.removeprefix(f"repos/{self.repo}")
        if path.startswith("/pulls?"):
            self.assertTrue(paginate)
            return self.pulls
        if path == "/git/ref/heads/main":
            return {"object": {"sha": self.base_sha}}
        if method != "GET":
            if self.colliding_branch and path == "/git/refs":
                raise subprocess.CalledProcessError(1, ["gh", "api"], stderr="Reference already exists")
            return {"html_url": "https://github.com/example/pr/1"}
        return self.responses[path]

    def writes(self):
        return [call.args for call in self.api.call_args_list
                if len(call.args) > 1 and call.args[1] != "GET"]

    def test_new_proposal_changes_only_metadata_on_a_new_versioned_branch(self):
        updates.publish(PROPOSAL)
        writes = self.writes()
        self.assertEqual([(url.removeprefix(f"repos/{self.repo}"), method)
                          for url, method, _ in writes],
                         [("/git/refs", "POST"), ("/contents/releases/pi.json", "PUT"), ("/pulls", "POST")])
        self.assertEqual(writes[0][2], {"ref": "refs/heads/automation/update-pi-1.1.0", "sha": "trusted"})
        self.assertEqual(json.loads(base64.b64decode(writes[1][2]["content"])), NEW)
        self.assertEqual(writes[1][2]["branch"], "automation/update-pi-1.1.0")
        self.assertEqual(writes[1][2]["sha"], "file-sha")
        self.assertEqual(writes[2][2]["base"], "main")
        self.assertEqual(writes[2][2]["head"], "automation/update-pi-1.1.0")

    def test_antigravity_validates_pin_and_reports_google_digest(self):
        previous, selected = agy_pin("1.0.0"), agy_pin("1.1.0")
        proposal = {"package": "antigravity-cli", "previous": previous, "selected": selected}
        for invalid in [{"url": "https://example.org/archive"}, {"hash": HASH}]:
            with self.assertRaises(ValueError):
                updates.publish({**proposal, "selected": {**selected, **invalid}})
        self.assertEqual(self.api.call_count, 0)
        self.responses["/contents/releases/antigravity-cli.json?ref=trusted"] = {
            "type": "file", "encoding": "base64", "sha": "file-sha",
            "content": base64.b64encode(json.dumps(previous).encode()).decode(),
        }
        updates.publish(proposal)
        _, commit, pr = self.writes()
        self.assertTrue(commit[0].endswith("/contents/releases/antigravity-cli.json"))
        self.assertEqual(json.loads(base64.b64decode(commit[2]["content"])), selected)
        body = pr[2]["body"]
        self.assertIn(f"{AGY_ROOT}/1.1.0/manifest.json", body)
        self.assertIn(selected["url"], body)
        self.assertIn("SHA-512 checked against the official Google release manifest", body)

    def test_app_proposal_identifies_core_prerequisite_and_manifest_evidence(self):
        package = "herdr-app"
        previous = {**OLD, "core_min": "0.9.0"}
        selected = {**NEW, "core_min": "2.0.1"}
        for name, pin in [(package, previous), ("herdr-core", OLD)]:
            self.responses[f"/contents/releases/{name}.json?ref=trusted"] = {
                "type": "file", "encoding": "base64", "sha": f"{name}-file-sha",
                "content": base64.b64encode(json.dumps(pin).encode()).decode(),
            }
        updates.publish({"package": package, "previous": previous, "selected": selected})
        _, commit, pr = self.writes()
        self.assertTrue(commit[0].endswith("/contents/releases/herdr-app.json"))
        self.assertEqual(json.loads(base64.b64decode(commit[2]["content"])), selected)
        body = pr[2]["body"]
        self.assertIn("https://releases.herdr.dev/app/latest.json", body)
        self.assertIn("official Herdr release manifest", body)
        self.assertIn("Requires herdr-core 2.0.1 or newer", body)

    def test_open_older_update_pr_is_untouched_even_on_a_later_page(self):
        self.pulls = [[], [{"head": {"ref": "automation/update-pi-1.0.1",
                                   "repo": {"full_name": self.repo}}}]]
        updates.publish(PROPOSAL)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.api.call_count, 1)

    def test_other_package_and_fork_prs_do_not_block_new_proposals(self):
        self.pulls = [[
            {"head": {"ref": "automation/update-codex-1.1.0", "repo": {"full_name": self.repo}}},
            {"head": {"ref": "automation/update-pi-1.1.0", "repo": {"full_name": "someone/fork"}}},
        ]]
        updates.publish(PROPOSAL)
        self.assertEqual(len(self.writes()), 3)

    def test_colliding_branch_stops_without_overwriting_or_recovering(self):
        self.colliding_branch = True
        with self.assertRaises(subprocess.CalledProcessError):
            updates.publish(PROPOSAL)
        self.assertEqual(len(self.writes()), 1)
        self.assertTrue(self.writes()[0][0].endswith("/git/refs"))

    def test_moved_base_and_untrusted_trigger_cannot_write(self):
        self.base_sha = "new-main"
        with self.assertRaisesRegex(ValueError, "moved"):
            updates.publish(PROPOSAL)
        self.assertEqual(self.writes(), [])
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request"}):
            with self.assertRaisesRegex(ValueError, "scheduled or manual"):
                updates.publish(PROPOSAL)
        self.assertEqual(self.writes(), [])


if __name__ == "__main__":
    unittest.main()
