#!/usr/bin/ucode -S
'use strict';

import * as ubus from 'ubus';
import * as uloop from 'uloop';

uloop.init();
let bus = ubus.connect();
if (!bus)
	exit(1);

let pending = false;
let timer = uloop.timer(1, function() {
	pending = false;
	if (!bus.call('service', 'list', { name: 'nikki' }))
		exit(1); // procd reconnects the watcher after ubus restarts.
	// All writes, including provider API requests, run under the native Nikki lock.
	let status = system(['/usr/libexec/nikki-service-guard', 'sync']);
	this.set(status == 0 ? 15000 : 5000);
});
function schedule() {
	if (!pending) {
		pending = true;
		timer.set(1000);
	}
}
let sub = bus.subscriber((event) => {
	if (event?.data?.name != 'nikki-service-guard')
		schedule();
}, () => schedule());
if (!sub || !sub.subscribe('service'))
	exit(1);
// ubus.connect() reinitializes uloop signals; restore kernel termination after setup.
assert(signal('TERM', 'default') == 'default');
assert(signal('INT', 'default') == 'default');
uloop.run();
// Release the subscription while its connection is still alive during shutdown.
sub.remove();
bus.disconnect();
uloop.done();
