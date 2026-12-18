#!/bin/sh
set -eu
. ./root/etc/init.d/zerotier

test_dir=$(mktemp -d)
trap 'rm -rf "$test_dir"' EXIT
CONF_DIR=$test_dir/etc/zerotier
FIXED_HOME_DIR=$test_dir/var/lib/zerotier-one

prepare_home
[ "$(readlink "$FIXED_HOME_DIR")" = "$CONF_DIR" ]
(ln() { exit 1; }; prepare_home)
rm "$FIXED_HOME_DIR"
ln -s "$test_dir/missing" "$FIXED_HOME_DIR"
prepare_home
[ "$(readlink "$FIXED_HOME_DIR")" = "$CONF_DIR" ]
rm "$FIXED_HOME_DIR"
mkdir "$FIXED_HOME_DIR"
echo keep > "$FIXED_HOME_DIR/identity.secret"
if prepare_home 2>/dev/null; then exit 1; fi
[ "$(cat "$FIXED_HOME_DIR/identity.secret")" = keep ]

# Simulate config_load's snapshot and record writes without touching system UCI.
config_get() {
	case "$1" in
		saved) saved=$uci_secret ;;
		saved_public) saved_public=$uci_public ;;
	esac
}
uci() {
	[ "$1" = batch ] || return 1
	cat > "$test_dir/batch"
}
if [ -z "${ZT_REAL_IDTOOL:-}" ]; then
	cat > "$test_dir/zerotier-idtool" <<-'MOCK'
		#!/bin/sh
		case "$1" in
			generate) printf 'node:%0128d' 1 ;;
			getpublic) printf node ;;
		esac
	MOCK
	chmod +x "$test_dir/zerotier-idtool"
	PATH="$test_dir:$PATH"
fi
uci_secret=
uci_public=
file=$CONF_DIR/identity.secret
prepare_identity test
original=$(cat "$file")
[ -n "$original" ]
for uci_secret in '' stale; do
	prepare_identity test
	[ "$(cat "$file")" = "$original" ]
	grep -Fq "test.secret='$original'" "$test_dir/batch"
done
uci_secret=$original
uci_public=$(cat "$CONF_DIR/identity.public")
rm "$file" "$test_dir/batch"
prepare_identity test
[ "$(cat "$file")" = "$original" ]
[ ! -e "$test_dir/batch" ]
echo broken > "$file"
if prepare_identity test 2>/dev/null; then exit 1; fi
[ "$(cat "$file")" = broken ]
