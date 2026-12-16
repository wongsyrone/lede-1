#!/bin/sh

# Called only under the native Nikki lock, after checking the live service and start flag.
. /lib/functions.sh
extra_command() { :; }
. /etc/init.d/nikki

config_load nikki
config_get_bool enabled config enabled 0
config_get_bool core_only config core_only 0
config_get_bool proxy_enabled proxy enabled 0
[ "$enabled" = 1 ] && [ "$core_only" = 0 ] && [ "$proxy_enabled" = 1 ] || exit 1
[ -f "$STARTED_FLAG_PATH" ] || exit 1

config_get tproxy_table routing tproxy_route_table 80
config_get tun_table routing tun_route_table 81
for table in "$tproxy_table" "$tun_table"; do
	case "$table" in ''|*[!0-9]*) exit 1 ;; esac
	[ "$table" -ge 1 ] && [ "$table" -le 252 ] || exit 1
done

# A new PID or a lost guard state alone does not imply missing routes.
routing_ready() {
	[ -f "$HIJACKED_FLAG_PATH" ] && nft list table inet nikki >/dev/null 2>&1 || return 1
	config_get tcp proxy tcp_mode
	config_get udp proxy udp_mode
	config_get device routing tun_device
	for version in 4 6; do
		config_get_bool use_ip proxy "ipv${version}_proxy" 0
		[ "$use_ip" = 1 ] || continue
		for mode in tproxy tun; do
			[ "$tcp" = "$mode" ] || [ "$udp" = "$mode" ] || continue
			if [ "$mode" = tun ]; then
				table=$tun_table
				dev=$device
			else
				table=$tproxy_table
				dev=lo
			fi
			[ -n "$dev" ] && [ -n "$(ip "-$version" rule list table "$table")" ] &&
				[ -n "$(ip "-$version" route show table "$table" dev "$dev" exact default)" ] || return 1
		done
	done
	return 0
}
routing_ready && exit 0

# Reuse upstream routing/TUN recovery. The separate DNS guard stays installed throughout.
for family in -4 -6; do
	for table in "$tproxy_table" "$tun_table"; do
		ip "$family" rule del table "$table" 2>/dev/null
		ip "$family" route flush table "$table" 2>/dev/null
	done
done
nft delete table inet nikki 2>/dev/null
service_started >/dev/null 2>&1
nft list table inet nikki >/dev/null 2>&1
