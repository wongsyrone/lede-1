#!/bin/sh
set -eu
. ./root/etc/init.d/zerotier

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
CONF_DIR=$tmp/etc/zerotier
FIXED_HOME_DIR=$tmp/var/lib/zerotier-one

prepare_home
[ "$(readlink "$FIXED_HOME_DIR")" = "$CONF_DIR" ]
(ln() { exit 1; }; prepare_home)
rm "$FIXED_HOME_DIR"
ln -s "$tmp/missing" "$FIXED_HOME_DIR"
prepare_home
[ "$(readlink "$FIXED_HOME_DIR")" = "$CONF_DIR" ]
rm "$FIXED_HOME_DIR"
mkdir "$FIXED_HOME_DIR"
echo keep > "$FIXED_HOME_DIR/identity.secret"
if prepare_home 2>/dev/null; then exit 1; fi
[ "$(cat "$FIXED_HOME_DIR/identity.secret")" = keep ]
