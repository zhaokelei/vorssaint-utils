#!/usr/bin/env python3
"""Apply the fork-only source patches to a Vorssaint checkout.

The Intel fork republishes upstream tags with three local changes that keep
the installed app self-updating and its macOS privacy grants intact:

  * The in-app update checker reads this fork's GitHub releases instead of
    upstream, so it offers the Intel build of the next upstream version.
  * The self-update installer accepts the fork's fixed local signing
    certificate (pinned by its leaf SHA-1) in addition to Apple's Developer
    ID team, and lets that certificate past Gatekeeper's notarization gate.
  * The fan-control helper's XPC requirements accept the same fixed
    certificate, matching the certificate the build is signed with.

Every replacement is guarded: if the expected upstream text is gone the
script stops instead of producing a silently half-patched build. Re-running
it on an already patched tree is a no-op.
"""

import argparse
import pathlib
import sys

# SHA-1 of the leaf certificate "Vorssaint Utils Signing" stored in the
# INTEL_SIGNING_P12_B64 secret. Replacing the certificate means updating this
# value (and rebuilding, which resets the TCC grants once).
CERT_SHA1 = "7A5F7FC0713FC895D51C2915CA9B4A0CE895379C"

UPDATE_SERVICE = "Sources/Vorssaint/Services/Update/UpdateService.swift"
INSTALLER = "Sources/Vorssaint/Services/Update/UpdateInstallerSupport.swift"
FAN_XPC = "Sources/Vorssaint/Services/FanControl/FanControlXPC.swift"

DMG_OLD = (
    '        DMG_VERIFY_REQ=\'anchor apple generic and certificate leaf[subject.OU] = "3D485NHW29"\''
)
DMG_NEW = (
    '        DMG_VERIFY_REQ=\'(anchor apple generic and certificate leaf[subject.OU] = "3D485NHW29") '
    'or certificate leaf = H"' + CERT_SHA1 + '"\''
)

GATE_OLD = """                    GATEKEEPER_OK=0
                    if /usr/sbin/spctl --status 2>/dev/null | /usr/bin/grep -q disabled; then
                        GATEKEEPER_OK=1
                    elif /usr/sbin/spctl -a -t exec "$STAGE" >/dev/null 2>&1; then
                        GATEKEEPER_OK=1
                    fi
                    VERIFY_REQ='identifier "com.vorssaint.utils" and anchor apple generic and certificate leaf[subject.OU] = "3D485NHW29"'"""

GATE_NEW = """                    GATEKEEPER_OK=0
                    FORK_SIGNED=0
                    if /usr/bin/codesign -v --strict -R='certificate leaf = H"@CERT@"' "$STAGE" 2>/dev/null; then
                        FORK_SIGNED=1
                    fi
                    if /usr/sbin/spctl --status 2>/dev/null | /usr/bin/grep -q disabled; then
                        GATEKEEPER_OK=1
                    elif /usr/sbin/spctl -a -t exec "$STAGE" >/dev/null 2>&1; then
                        GATEKEEPER_OK=1
                    elif [ "$FORK_SIGNED" = 1 ]; then
                        # The fork's Intel build is signed with a fixed local certificate and
                        # is not notarized, so Gatekeeper cannot assess it. The pinned
                        # certificate keeps TCC grants (Screen Recording, Accessibility)
                        # across updates, so this build is the one this app installs.
                        GATEKEEPER_OK=1
                    fi
                    VERIFY_REQ='identifier "com.vorssaint.utils" and ((anchor apple generic and certificate leaf[subject.OU] = "3D485NHW29") or certificate leaf = H"@CERT@")'""".replace("@CERT@", CERT_SHA1)

FAN_APP_OLD = (
    r'''        return "anchor apple generic and certificate leaf[subject.OU] = \"\(teamID)\" and identifier \"\(appBundleID)\""'''
)
FAN_APP_NEW = (
    r'''        return "identifier \"\(appBundleID)\" and ((anchor apple generic and certificate leaf[subject.OU] = \"\(teamID)\") or certificate leaf = H\"'''
    + CERT_SHA1
    + r'''\")"'''
)

FAN_HELPER_OLD = (
    r'''        return "anchor apple generic and certificate leaf[subject.OU] = \"\(teamID)\" and identifier \"\(helperID)\""'''
)
FAN_HELPER_NEW = (
    r'''        return "identifier \"\(helperID)\" and ((anchor apple generic and certificate leaf[subject.OU] = \"\(teamID)\") or certificate leaf = H\"'''
    + CERT_SHA1
    + r'''\")"'''
)

EDITS = [
    (
        UPDATE_SERVICE,
        '    private let repository = "vorssaint/vorssaint-utils"',
        '    private let repository = "zhaokelei/vorssaint-utils"',
        "update checker reads this fork",
    ),
    (
        INSTALLER,
        DMG_OLD,
        DMG_NEW,
        "installer accepts the fork's signed DMG",
    ),
    (
        INSTALLER,
        GATE_OLD,
        GATE_NEW,
        "installer accepts the fork's signed app past Gatekeeper",
    ),
    (
        FAN_XPC,
        FAN_APP_OLD,
        FAN_APP_NEW,
        "fan control XPC requirement for the app",
    ),
    (
        FAN_XPC,
        FAN_HELPER_OLD,
        FAN_HELPER_NEW,
        "fan control XPC requirement for the helper",
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".", help="checkout root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    texts = {}
    for path, _, _, _ in EDITS:
        if path not in texts:
            file = root / path
            if not file.is_file():
                print(f"::error file={path}::missing source file {path}", file=sys.stderr)
                return 1
            texts[path] = file.read_text(encoding="utf-8")

    applied, skipped, failures = [], [], []
    for path, old, new, label in EDITS:
        body = texts[path]
        if new in body:
            skipped.append(label)
            continue
        if old not in body:
            failures.append(f"{path}: {label} (expected text not found)")
            continue
        texts[path] = body.replace(old, new, 1)
        applied.append(label)

    for line in failures:
        print(f"::error::{line}", file=sys.stderr)
    if failures:
        print("the upstream sources moved; update apply-fork-updates.py", file=sys.stderr)
        return 1

    for path, body in texts.items():
        (root / path).write_text(body, encoding="utf-8", newline="\n")

    print(f"fork-updates: applied {len(applied)}, already present {len(skipped)}")
    for label in applied:
        print(f"  + {label}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
