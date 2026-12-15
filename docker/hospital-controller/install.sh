#!/usr/bin/env bash
set -eo pipefail

# Build the public Siemens source with the FAU-RCC Humble compatibility patch.
revision=bf678d59c9f751d96ca5b5a5eb53ac05a79af8ac
source_dir=$(mktemp -d)
trap 'rm -rf "$source_dir"' EXIT
git -C "$source_dir" init -q
git -C "$source_dir" fetch -q --depth 1 https://github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER.git "$revision"
git -C "$source_dir" checkout -q --detach FETCH_HEAD
git -C "$source_dir" apply /tmp/sti-hospital-controller/humble.patch

source /opt/ros/humble/setup.bash
cd "$source_dir"
env -u COLCON_DEFAULTS_FILE -u COLCON_LOG_PATH colcon build --merge-install --install-base /opt/sti-hospital-controller \
    --cmake-args -DBUILD_TESTING=OFF --executor sequential
install -m 644 LICENSE NOTICE THIRD_PARTY_LICENSES.md /opt/sti-hospital-controller/
