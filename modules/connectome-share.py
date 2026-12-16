"""Share a directory with the resident until unmount or reboot."""

import argparse
from collections import Counter, defaultdict
import fcntl
from itertools import batched
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
from urllib.parse import quote_from_bytes, unquote_to_bytes

OPERATOR, RESIDENT, PROJECTS = sys.argv[1:4]
ROOT = Path(PROJECTS)
TAG = "x-connectome-share="


def mounts():
    # libmount keeps x-* options with the live mount. Don't guess ownership
    # from the target directory or from a matching filesystem alone.
    table = subprocess.check_output(["findmnt", "-mlJ", "-o", "TARGET,OPTIONS"])
    result = defaultdict(list)
    for row in json.loads(table)["filesystems"]:
        tag = next((o for o in row["options"].split(",") if o.startswith(TAG)), None)
        source = os.fsdecode(unquote_to_bytes(tag[len(TAG) :])) if tag else None
        result[Path(row["target"])].append(source)
    return result


def mounted_source(table, target):
    sources = table.get(target, [])
    if any(target in path.parents for path in table) or (
        sources and (len(sources) != 1 or not sources[0])
    ):
        raise ValueError(f"{target}: unexpected or nested mount, inspect with findmnt")
    return sources[0] if sources else None


def contents(source):
    # Count links before granting access. A change affects every name of
    # the inode, including any outside this tree.
    files = {}
    links = Counter()
    pending = [source]
    while pending:
        path = pending.pop()
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            pending.extend(path.iterdir())
        elif stat.S_ISREG(info.st_mode):
            if info.st_nlink > 1:
                links[info.st_dev, info.st_ino] += 1
        elif stat.S_ISLNK(info.st_mode):
            continue
        else:
            raise ValueError(f"{path}: expected a regular file or directory")
        files[path] = info

    for path, info in files.items():
        if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            if links[info.st_dev, info.st_ino] != info.st_nlink:
                raise ValueError(f"{path}: hard link outside the shared tree")
    return files


def grants(path, info, acl, users):
    # getfacl -e reports the permissions that survive the mask. Before
    # widening it, keep unrelated masked entries at their effective rights.
    effective = {}
    masked = {}
    for line in acl.splitlines():
        entry, *comment = line.split()
        key, _, raw = entry.rpartition(":")
        rights = comment[0].split(":")[-1] if comment else raw
        effective[key] = rights
        if rights != raw:
            masked[key] = rights

    directory = stat.S_ISDIR(info.st_mode)
    # Keep read-only files (notably loose Git objects) read-only.
    need = set("rwx" if directory else "r")
    if info.st_mode & stat.S_IWUSR:
        need.add("w")
    if info.st_mode & stat.S_IXUSR:
        need.add("x")
    changes = {}
    for prefix in ("", "default:") if directory else ("",):
        for uid in users:
            owner = not prefix and uid == info.st_uid
            key = prefix + "user:" + ("" if owner else str(uid))
            have = effective.get(key, "")
            if need.issubset(have):
                continue
            if not prefix and uid == os.getuid() and not owner:
                # A collaborator's file may already be accessible via a group.
                mode = os.R_OK | (os.W_OK if "w" in need else 0) | (os.X_OK if "x" in need else 0)
                if os.access(path, mode):
                    continue
            if owner or info.st_uid != os.getuid():
                raise ValueError(f"{path}: {OPERATOR} cannot grant the required access")
            changes[key] = "".join(c for c in "rwx" if c in need or c in have)
    if changes:
        return ",".join(f"{key}:{rights}" for key, rights in (masked | changes).items())


def prepare(source):
    users = (os.getuid(), pwd.getpwnam(RESIDENT).pw_uid)
    files = contents(source)
    # Batch by identical edits so a large checkout doesn't fork per file.
    for paths in batched(files, 128):
        output = subprocess.check_output(
            ["getfacl", "-cnep", "--", *paths], text=True, env=dict(os.environ, LC_ALL="C")
        )
        edits = defaultdict(list)
        for path, acl in zip(paths, output.rstrip().split("\n\n"), strict=True):
            change = grants(path, files[path], acl, users)
            if change:
                edits[change].append(path)
        for change, group in edits.items():
            subprocess.run(["setfacl", "-m", change, "--", *group], check=True)


def admin(*args):
    subprocess.run(["sudo", "--", *args], check=True)


def protected(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"{path}: expected a protected root-owned directory")


def share(table, source, target):
    if source == ROOT or ROOT in source.parents or source in ROOT.parents:
        raise ValueError(f"{source}: overlaps the projects root")
    if not source.is_dir():
        raise ValueError(f"{source}: expected a directory")
    existing = mounted_source(table, target)
    if existing:
        if existing != str(source) or not source.samefile(target):
            raise ValueError(
                f"{target.name} already mounted from {existing}, inspect before replacing"
            )
    elif os.path.lexists(target):
        protected(target)
        if any(target.iterdir()):
            raise ValueError(f"{target}: refusing to cover a nonempty directory")

    # A nonrecursive bind would expose the files hidden under a submount.
    for mount in table:
        if source in mount.parents:
            raise ValueError(f"{mount}: nested mount under {source}")
    prepare(source)
    if not existing:
        tag = TAG + quote_from_bytes(os.fsencode(source))
        # mount --mkdir applies the caller's umask. After reboot the
        # operator must be able to check that the bare directory is empty.
        if not target.exists():
            admin("mkdir", "-m", "0755", "--", target)
        admin("mount", "-o", f"bind,nosuid,nodev,{tag}", "--", source, target)
    # Combining the propagation change with --bind drops x-* on some versions of libmount.
    admin("mount", "--make-private", "--", target)
    if mounted_source(mounts(), target) != str(source) or not source.samefile(target):
        raise ValueError(f"{target}: could not verify bind mount, inspect with findmnt")
    print(f"{target.name}\t{source}")


def share_target(name):
    if not name or "/" in name or name in (".", "..") or not name.isprintable():
        raise ValueError(f"invalid share name: {name!r}")
    return ROOT / name


def run(args):
    table = mounts()
    if args.list:
        for target in sorted(table):
            if target.parent == ROOT:
                print(f"{target.name}\t{mounted_source(table, target)}")
        return

    if args.unshare is not None:
        target = share_target(args.unshare)
        if mounted_source(table, target):
            admin("umount", "--", target)
            admin("rmdir", "--", target)
        return

    path = args.path or Path.cwd()
    if path.is_symlink():
        raise ValueError(f"{path}: select the source directory directly")
    source = path.resolve(strict=True)
    name = args.alias if args.alias is not None else source.name
    share(table, source, share_target(name))


def main():
    parser = argparse.ArgumentParser(
        prog="connectome-share",
        description=__doc__,
        epilog=f"Requires a protected {ROOT}. Unsharing leaves permissions and edits intact.",
    )
    parser.add_argument("path", nargs="?", type=Path, help="directory to share (default: cwd)")
    parser.add_argument("--as", dest="alias", metavar="NAME", help="override the directory name")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="list current shares")
    mode.add_argument("--unshare", metavar="NAME", help="unmount a share")
    args = parser.parse_args(sys.argv[4:])
    if (args.list or args.unshare is not None) and (args.path or args.alias is not None):
        parser.error("PATH and --as are only for sharing")
    if os.getuid() != pwd.getpwnam(OPERATOR).pw_uid:
        parser.error(f"run as {OPERATOR}, without sudo")
    if not ROOT.exists():
        parser.error(f"host setup required: missing {ROOT}")
    protected(ROOT.parent)
    protected(ROOT)
    fd = os.open(ROOT, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        run(args)
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f"connectome-share: {error}")
    except subprocess.CalledProcessError as error:
        sys.exit(f"connectome-share: {error.cmd[0]} failed ({error.returncode})")
