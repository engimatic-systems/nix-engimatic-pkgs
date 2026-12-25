#!/usr/bin/env python3
"""Propose official release pins without executing downloaded code."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.parse
import urllib.request


ROOT = Path(__file__).resolve().parent.parent
PACKAGES = {
    "codex": ("openai/codex", "rust-v", "codex-package-x86_64-unknown-linux-musl.tar.gz"),
    "pi": ("earendil-works/pi", "v", "pi-linux-x64.tar.gz"),
}
HERDR_MANIFESTS = {
    "herdr-app": "https://releases.herdr.dev/app/latest.json",
    "herdr-core": "https://releases.herdr.dev/core/latest.json",
}
AGY = "antigravity-cli"
AGY_ROOT = "https://storage.googleapis.com/antigravity-public/antigravity-cli"
ALL_PACKAGES = (*PACKAGES, *HERDR_MANIFESTS, AGY)
HTTP_HEADERS = {"User-Agent": "nix-engimatic-pkgs-release-updater/1.0"}
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", re.ASCII)


def require(condition, message):
    """Return None if condition is truthy; otherwise raise ValueError(message)."""
    if not condition:
        raise ValueError(message)


def version_tuple(version):
    """Validate a stable version string and return its three integer components.

    Accept only major.minor.patch, with no leading zeroes, suffixes, or build
    metadata, and fewer than 40 characters. Raise ValueError on other inputs.
    The returned tuple supports numeric version comparison; no I/O is performed.
    """
    require(isinstance(version, str) and len(version) < 40 and VERSION.fullmatch(version),
            "expected a stable major.minor.patch version")
    return tuple(map(int, version.split(".")))


def validate_agy_url(version, url):
    """Google includes a numeric build ID in its versioned Linux archive path."""
    prefix = re.escape(f"{AGY_ROOT}/{version}-")
    require(isinstance(url, str) and
            re.fullmatch(prefix + r"[0-9]+/linux-x64/cli_linux_x64\.tar\.gz", url),
            "unexpected Antigravity archive URL")


def hash_algorithm(package):
    return "sha512" if package == AGY else "sha256"


def validate_pin(pin, package=None):
    """Return the same pin dict after validating its version and hash syntax.

    Require a stable version and canonical SRI for the upstream digest.
    Check the minimum core version for Herdr Desktop and URL for Antigravity.
    Do not copy/mutate the dict, fetch an archive, or verify its actual bytes.
    """
    fields = {"version", "hash"}
    if package == "herdr-app":
        fields.add("core_min")
    if package == AGY:
        fields.add("url")
    require(isinstance(pin, dict) and set(pin) == fields, "unexpected release pin fields")
    if package == "herdr-app":
        version_tuple(pin["core_min"])
    version_tuple(pin["version"])
    if package == AGY:
        validate_agy_url(pin["version"], pin["url"])
    value = pin["hash"]
    algorithm = hash_algorithm(package)
    prefix = algorithm + "-"
    require(isinstance(value, str) and value.startswith(prefix), f"expected {algorithm} SRI")
    raw = base64.b64decode(value[len(prefix):], validate=True)
    require(len(raw) == hashlib.new(algorithm).digest_size and
            prefix + base64.b64encode(raw).decode() == value, f"expected canonical {algorithm} SRI")
    return pin


def encode_pin(pin, package=None):
    """Validate a pin and return two-space-indented JSON with a trailing newline.

    Preserve the dict's field order. Validation errors propagate; this only
    produces text and does not write a file or change the input.
    """
    return json.dumps(validate_pin(pin, package), indent=2) + "\n"


def api(endpoint, method="GET", payload=None, paginate=False):
    """Call gh api and return decoded JSON, or None for an empty response.

    endpoint is a GitHub API path; payload, when supplied, is JSON sent on
    stdin. paginate=True returns a list of page responses without flattening
    them. Authentication comes from gh's inherited environment/configuration.
    Callers own endpoint, method, and permission choices: this helper can
    mutate remote state. Process failures and JSON/serialization errors
    propagate; there is no application-level retry or recovery here.
    """
    command = ["gh", "api", "--method", method, endpoint]
    if paginate:
        command += ["--paginate", "--slurp"]
    if payload is not None:
        command += ["--input", "-"]
    result = subprocess.run(command, input=json.dumps(payload) if payload is not None else None,
                            text=True, capture_output=True, check=True)
    return json.loads(result.stdout) if result.stdout.strip() else None


def release_urls(package, version):
    """Return (release_page_url, archive_url) for a configured package/version.

    Callers must already have validated version. Format the fixed upstream
    metadata and archive URLs without checking whether the release exists.
    """
    if package in HERDR_MANIFESTS:
        manifest = HERDR_MANIFESTS[package]
        channel = manifest.removesuffix("/latest.json")
        return manifest, f"{channel}/{version}/{package}-linux-x86_64.tar.gz"
    repo, prefix, asset = PACKAGES[package]
    tag = prefix + version
    return (f"https://github.com/{repo}/releases/tag/{tag}",
            f"https://github.com/{repo}/releases/download/{tag}/{asset}")


def select_github_asset(package, release):
    """Validate GitHub release metadata and return (version, URL, SHA-256 hex).

    Expect a configured package and a decoded GitHub release object. Require
    an explicitly non-draft, non-prerelease stable tag, the exact release URL,
    and exactly one expected platform archive with its exact URL and digest.
    Invalid release fields raise ValueError; malformed API structures may
    also raise key/type errors. This inspects metadata only, not asset bytes.
    """
    _, prefix, name = PACKAGES[package]
    require(release.get("draft") is False and release.get("prerelease") is False,
            "refusing draft or prerelease")
    tag = release.get("tag_name", "")
    require(isinstance(tag, str) and tag.startswith(prefix), "unexpected release tag")
    version = tag[len(prefix):]
    version_tuple(version)
    release_url, asset_url = release_urls(package, version)
    require(release.get("html_url") == release_url, "unexpected release URL")
    assets = [asset for asset in release.get("assets", []) if asset.get("name") == name]
    require(len(assets) == 1, "expected exactly one platform archive")
    asset = assets[0]
    require(asset.get("browser_download_url") == asset_url, "unexpected archive URL")
    digest = asset.get("digest", "")
    require(isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest),
            "missing or invalid upstream SHA-256 digest")
    return version, asset_url, digest[7:]


def select_herdr_asset(package, manifest):
    """Validate the fixed Herdr target and archive URL before downloading."""
    require(isinstance(manifest, dict), "invalid Herdr release manifest")
    version = manifest.get("version")
    version_tuple(version)
    if package == "herdr-app":
        version_tuple(manifest.get("core_min"))
    targets = manifest.get("targets")
    require(isinstance(targets, dict) and isinstance(targets.get("linux-x86_64"), dict),
            "expected linux-x86_64 in Herdr release targets")
    target = targets["linux-x86_64"]
    _, asset_url = release_urls(package, version)
    require(target.get("url") == asset_url, "unexpected archive URL")
    digest = target.get("sha256")
    require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest),
            "missing or invalid upstream SHA-256 digest")
    return version, asset_url, digest


class HTTPSRedirects(urllib.request.HTTPRedirectHandler):
    """Allow urllib's normal redirect handling only for HTTPS destinations."""

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        """Delegate urllib's redirect callback after checking newurl's scheme.

        Raise ValueError for non-HTTPS destinations; otherwise return the
        superclass result. Hostnames are not restricted, allowing GitHub's CDN.
        """
        require(urllib.parse.urlparse(newurl).scheme == "https", "non-HTTPS asset redirect")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def fetch_metadata(url):
    """Read bounded release metadata over HTTPS without credentials."""
    opener = urllib.request.build_opener(HTTPSRedirects())
    request = urllib.request.Request(url, headers=HTTP_HEADERS)
    with opener.open(request, timeout=60) as response:
        contents = response.read(1024 * 1024 + 1)
    require(len(contents) <= 1024 * 1024, "release metadata exceeds 1 MiB limit")
    return contents


def agy_manifest_url(version):
    return f"{AGY_ROOT}/{version}/manifest.json"


def fetch_manifest(package):
    if package == AGY:
        version = fetch_metadata(f"{AGY_ROOT}/latest").decode("ascii").strip()
        version_tuple(version)
        manifest = json.loads(fetch_metadata(agy_manifest_url(version)))
        require(isinstance(manifest, dict) and manifest.get("version") == version,
                "Antigravity manifest disagrees with latest version")
        return manifest
    return json.loads(fetch_metadata(HERDR_MANIFESTS[package]))


def select_agy_asset(manifest):
    version = manifest.get("version")
    version_tuple(version)
    platforms = manifest.get("platforms")
    require(isinstance(platforms, dict) and isinstance(platforms.get("linux-x64"), dict),
            "expected linux-x64 in Antigravity platforms")
    asset = platforms["linux-x64"]
    validate_agy_url(version, asset.get("url"))
    digest = asset.get("sha512")
    require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{128}", digest),
            "missing or invalid upstream SHA-512 digest")
    return version, asset["url"], digest


def download_digest(url, algorithm):
    """Stream an expected archive URL and return its lowercase hex digest.

    Callers supply the official HTTPS URL validated by the asset selector. Redirects
    must stay HTTPS. Send no authentication token and never save, extract, or
    execute the archive. Reject empty responses and downloads over 1 GiB with
    ValueError. Network errors propagate. The 60-second socket timeout is not
    a deadline for the complete download; the workflow also limits job time.
    """
    # No token is sent to release assets or their CDN redirects. Never extract/run them.
    digest = hashlib.new(algorithm)
    size = 0
    opener = urllib.request.build_opener(HTTPSRedirects())
    request = urllib.request.Request(url, headers=HTTP_HEADERS)
    with opener.open(request, timeout=60) as response:
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            require(size <= 1024 * 1024 * 1024, "archive exceeds 1 GiB limit")
            digest.update(chunk)
    require(size > 0, "empty archive")
    return digest.hexdigest()


def candidate(package, current, release, fetch_digest=None):
    """Return a verified upgrade proposal, or None for the unchanged selection.

    Validate current and the release metadata before fetching the archive.
    fetch_digest(URL) must return its upstream hex digest; the default performs
    network I/O. Even an unchanged version is fetched and hash-checked.
    Reject downgrades, upstream/download digest disagreement, and changed
    bytes for the currently selected version. Validation/fetch errors propagate.

    The result is {"package", "previous", "selected"}; previous references
    current, and selected is a new version/hash dict. Inputs are not modified.
    Digest agreement establishes byte identity, not release safety.
    """
    validate_pin(current, package)
    if package == AGY:
        version, url, expected = select_agy_asset(release)
    elif package in HERDR_MANIFESTS:
        version, url, expected = select_herdr_asset(package, release)
    else:
        version, url, expected = select_github_asset(package, release)
    require(version_tuple(version) >= version_tuple(current["version"]), "refusing downgrade")
    algorithm = hash_algorithm(package)
    actual = fetch_digest(url) if fetch_digest else download_digest(url, algorithm)
    require(actual == expected, "downloaded archive does not match upstream digest")
    selected = {"version": version,
                "hash": algorithm + "-" + base64.b64encode(bytes.fromhex(actual)).decode()}
    if package == AGY:
        selected["url"] = url
    if package == "herdr-app":
        selected["core_min"] = release["core_min"]
    if version == current["version"]:
        require(selected["hash"] == current["hash"],
                "selected release archive changed; manual investigation required")
        require(selected == current, "selected release metadata changed; manual investigation required")
        return None
    return {"package": package, "previous": current, "selected": selected}


def validate_candidate(value):
    """Return the same proposal after checking its shape and version progression.

    Require exactly {"package", "previous", "selected"}, a configured package,
    valid pins, and selected.version strictly newer than previous.version.
    Raise on invalid input without changing it or performing I/O. This does
    not repeat discovery's download/digest verification or check remote state.
    """
    require(isinstance(value, dict) and set(value) == {"package", "previous", "selected"},
            "unexpected proposal fields")
    package = value["package"]
    require(package in ALL_PACKAGES, "unknown package")
    validate_pin(value["previous"], package)
    validate_pin(value["selected"], package)
    require(version_tuple(value["selected"]["version"]) > version_tuple(value["previous"]["version"]),
            "proposal must advance the selected version")
    return value


def read_pin(package):
    """Read and validate the pin for a configured package."""
    return validate_pin(json.loads((ROOT / "releases" / f"{package}.json").read_text()), package)


def core_prerequisite(app_pin, core_pin):
    """Describe an unmet app prerequisite against the selected core pin."""
    need, have = app_pin["core_min"], core_pin["version"]
    if version_tuple(have) < version_tuple(need):
        return f"Requires herdr-core {need} or newer. Update the core pin first (currently {have})."
    return None


def inspect(packages):
    """Read local pins and return verified upgrade proposals in package order.

    Read each package's current pin and latest upstream metadata, and verify
    its archive through candidate(). Log each result to stderr and omit
    unchanged pins.
    File, API, parsing, and verification errors stop the call; no partial list
    is returned. Do not write pins, branches, or PRs, or check for open PRs.
    """
    proposals = []
    for package in packages:
        current = read_pin(package)
        release = (api(f"repos/{PACKAGES[package][0]}/releases/latest")
                   if package in PACKAGES else fetch_manifest(package))
        value = candidate(package, current, release)
        print(f"{package}: {current['version']} -> "
              f"{value['selected']['version'] if value else 'unchanged (digest verified)'}", file=sys.stderr)
        if package == "herdr-app":
            selected = value["selected"] if value else current
            prerequisite = core_prerequisite(selected, read_pin("herdr-core"))
            if prerequisite:
                print(f"{package}: {prerequisite}", file=sys.stderr)
        if value:
            proposals.append(value)
    return proposals


def contents(repo, package, ref):
    """Fetch release metadata at ref and return (GitHub file response, valid pin).

    repo and package select the pin file; ref is a branch,
    tag, or commit and is URL-escaped. Require an API-reported base64 file,
    decode its JSON, and validate the pin. Preserve the response's blob SHA
    for the later conditional file update. API/decoding/validation errors
    propagate. This helper only reads remote state.
    """
    path = f"releases/{package}.json"
    data = api(f"repos/{repo}/contents/{path}?ref={urllib.parse.quote(ref, safe='')}")
    require(data.get("type") == "file" and data.get("encoding") == "base64", "expected regular metadata file")
    return data, validate_pin(json.loads(base64.b64decode(data["content"])), package)


def publish(value):
    """Create one metadata-only update PR, or leave an open package PR untouched.

    value must be a discovery-produced proposal; only its structure is
    revalidated here. Require GITHUB_REPOSITORY, GITHUB_EVENT_NAME, GITHUB_SHA,
    and gh authentication with contents/PR write access. Environment checks
    guard expected invocation context; they do not authenticate the caller.

    Print a skip message for an existing same-repository update PR. Otherwise
    check the base against discovery, create a fresh versioned branch, commit
    its pin, and open a PR; print its URL and return None. Validation/API errors
    propagate. The workflow must serialize publishers. Writes are separate
    operations: failures can leave a branch/commit requiring manual cleanup.
    Never refresh an existing proposal, execute assets, approve CI, or merge.
    """
    # 1. Validate the proposal and expected repository/workflow context.
    value = validate_candidate(value)
    package, previous, selected = value["package"], value["previous"], value["selected"]
    repo = os.environ["GITHUB_REPOSITORY"]
    require(repo == "engimatic-systems/nix-engimatic-pkgs", "unexpected destination repository")
    require(os.environ.get("GITHUB_EVENT_NAME") in {"schedule", "workflow_dispatch"},
            "publisher only runs from scheduled or manual workflows")

    # 2. Leave any open update PR for this package untouched.
    prefix = f"automation/update-{package}-"
    pages = api(f"repos/{repo}/pulls?state=open&per_page=100", paginate=True)
    if any(pull["head"]["ref"].startswith(prefix)
           and (pull["head"].get("repo") or {}).get("full_name") == repo
           for page in pages for pull in page):
        print(f"{package}: existing update PR left untouched")
        return

    # 3. Confirm the base commit and previous pin still match discovery.
    base = api(f"repos/{repo}")["default_branch"]
    base_ref = api(f"repos/{repo}/git/ref/heads/{base}")
    base_sha = base_ref["object"]["sha"]
    require(base_sha == os.environ["GITHUB_SHA"],
            "default branch moved since discovery; rerun the workflow")
    path = f"releases/{package}.json"
    file_data, base_pin = contents(repo, package, base_sha)
    require(base_pin == previous, "base selection changed; rediscover the release")
    prerequisite = None
    if package == "herdr-app":
        _, core_pin = contents(repo, "herdr-core", base_sha)
        prerequisite = core_prerequisite(selected, core_pin)

    # 4. Create a fresh versioned branch from the checked base commit.
    # Creation fails if this branch exists. Never reuse or overwrite a proposal.
    branch = prefix + selected["version"]
    api(f"repos/{repo}/git/refs", "POST", {"ref": f"refs/heads/{branch}", "sha": base_sha})

    # 5. Commit only the selected version/hash metadata on that branch.
    api(f"repos/{repo}/contents/{path}", "PUT", {
        "message": f"Update {package} to {selected['version']}", "branch": branch,
        "sha": file_data["sha"], "content": base64.b64encode(encode_pin(selected, package).encode()).decode(),
    })

    # 6. Open the PR with evidence and the human CI approval instructions.
    if package == AGY:
        release_url, asset_url = agy_manifest_url(selected["version"]), selected["url"]
        digest_source = "SHA-512 checked against the official Google release manifest"
    else:
        release_url, asset_url = release_urls(package, selected["version"])
        source = ("official Herdr release manifest" if package in HERDR_MANIFESTS
                  else "upstream GitHub asset digest")
        digest_source = f"SHA-256 checked against the {source}"
    release_label = "Upstream release notes" if package in PACKAGES else "Upstream release manifest"
    body = (f"Update {package} from {previous['version']} to {selected['version']}.\n\n"
            f"[{release_label}]({release_url}) · [Official archive]({asset_url})\n\n"
            f"Archive downloaded and {digest_source}.\n"
            f"Pinned SRI: `{selected['hash']}`\n\n"
            "No downloaded code was executed during discovery or PR creation. "
            "Approve the PR workflows to run the offline package checks, then review "
            "the release before merging. Digest verification establishes byte identity, "
            "not upstream safety. A merge does not deploy any host.\n")
    if prerequisite:
        body += f"\n{prerequisite} Package checks enforce this minimum.\n"
    pull = api(f"repos/{repo}/pulls", "POST", {
        "title": f"Update {package} to {selected['version']}", "body": body, "head": branch, "base": base,
    })
    print(pull["html_url"])


def main():
    """Dispatch the CLI from sys.argv; return None on successful execution.

    check prints a JSON proposal list to stdout. With --github-output, also
    append proposals=<JSON> to the step-output file named by GitHub's built-in
    GITHUB_OUTPUT. Without that flag, check needs no Actions-specific variables.

    publish parses the custom PROPOSAL environment variable supplied by our
    workflow's matrix job and passes it to publish(), with that function's
    environment and write requirements. Missing variables, invalid JSON, and
    helper failures propagate to the entry-point error handler. argparse
    handles help/usage exits; this function neither retries nor rolls back.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="download/hash official assets and print proposals; no writes")
    check.add_argument("package", choices=["all", *ALL_PACKAGES], default="all", nargs="?")
    check.add_argument("--github-output", action="store_true")
    commands.add_parser("publish", help="publish the validated PROPOSAL environment value from Actions")
    args = parser.parse_args()
    if args.command == "check":
        result = inspect(ALL_PACKAGES if args.package == "all" else [args.package])
        encoded = json.dumps(result, separators=(",", ":"))
        print(encoded)
        if args.github_output:
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                output.write(f"proposals={encoded}\n")
    else:
        publish(json.loads(os.environ["PROPOSAL"]))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        # Avoid dumping subprocess payloads or authentication environment values.
        print(f"Update failed: {error}", file=sys.stderr)
        sys.exit(1)
