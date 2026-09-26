# Development and release workflow

The Git repository is the source of truth from v0.5.5 onward. Raw H-NET captures,
local `config.yml`, runtime state and P1P2MQTT firmware patches are intentionally
kept outside the repository.

## Normal change flow

1. Start from a clean `main` branch.
2. Apply a reviewed Git patch with `tools/apply_patch.sh`.
3. The helper runs the offline self-test before the change is kept.
4. Commit the change.
5. Build the installable source archive from Git with `tools/build_release.sh`.
6. Install that exact archive on the target host.

Example:

```bash
git checkout main
git pull --ff-only
./tools/apply_patch.sh /tmp/PATCH_v0.5.6_to_v0.5.7.patch --commit "Release v0.5.7"
./tools/build_release.sh HEAD
```

The release archive is created under `dist/` using `git archive`, so local files,
credentials, captures and runtime state cannot accidentally enter the package.

## Applying patches supplied during development

`tools/apply_patch.sh` requires a clean working tree. It first runs
`git apply --check`, applies the patch to the index, runs `selftest.py` and reverts
the patch automatically if the self-test fails.

```bash
./tools/apply_patch.sh /path/to/change.patch
# inspect the staged change
git diff --cached
# then commit manually
git commit -m "Describe the change"
```

Or commit after successful validation in one step:

```bash
./tools/apply_patch.sh /path/to/change.patch --commit "Describe the change"
```

## Creating a patch between Git revisions

```bash
./tools/make_patch.sh v0.5.5 HEAD
```

The result is a binary-safe `git diff` patch under `dist/` and can be applied by
`tools/apply_patch.sh` on another clone at the same base revision.

## Building a release archive

```bash
./tools/build_release.sh HEAD
```

This runs the offline self-test for `HEAD`, extracts `VERSION` from
`hnet2mqtt.py`, creates `dist/hnet2mqtt-vX.Y.Z.tar.gz`, and writes the SHA-256
checksum beside it.

For a tagged release:

```bash
./tools/build_release.sh v0.5.7
```

## Installing a built archive on the reference host

The existing reference installation uses versioned directories such as
`~/hnet2mqtt_v0_5_5` and a system-level `hnet2mqtt.service`. The generic helper
keeps that layout while deriving the current directory from the installed unit:

```bash
./tools/install_release.sh dist/hnet2mqtt-v0.5.7.tar.gz
```

It preserves `config.yml` and persistent state, creates a backup, creates a fresh
virtual environment, runs the offline self-test before stopping the live service,
updates the systemd unit only after validation, and restores the previous unit if
the new service fails to start.

Environment overrides are available when needed:

```bash
HNET_UNIT=/etc/systemd/system/hnet2mqtt.service \
HNET_SERVICE=hnet2mqtt.service \
HNET_INSTALL_ROOT="$HOME" \
./tools/install_release.sh dist/hnet2mqtt-v0.5.7.tar.gz
```

## Release discipline

A decoder change is not complete until the relevant documentation and validation
evidence are updated. Keep protocol certainty explicit: confirmed mappings,
candidates and unknowns must not be silently merged.
