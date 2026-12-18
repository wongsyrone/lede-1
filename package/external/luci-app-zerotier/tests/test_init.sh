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

first=0123456789abcdef
second=0123456789abcdee
config_get() { networks="$first $second"; }
config_get_bool() { eval "$1=\${override:-$4}"; }
dir=$CONF_DIR/networks.d
mkdir -p "$dir"
echo membership > "$dir/$first.conf"
printf 'allowDNS=1\n allowDNS = 1\n# allowDNS=1\ncustom=keep' > "$dir/$first.local.conf"
prepare_networks test
prepare_networks test
[ "$(cat "$dir/$first.conf")" = membership ]
[ -f "$dir/$second.conf" ]
for id in "$first" "$second"; do
	[ "$(grep '^allow' "$dir/$id.local.conf")" = "allowDNS=0
allowDefault=0
allowGlobal=0
allowManaged=1" ]
done
grep -qx 'custom=keep' "$dir/$first.local.conf"
grep -qx '# allowDNS=1' "$dir/$first.local.conf"
override=1
prepare_networks test
[ "$(grep -c '^allow.*=1$' "$dir/$second.local.conf")" = 4 ]
first=../invalid
if prepare_networks test; then exit 1; fi
