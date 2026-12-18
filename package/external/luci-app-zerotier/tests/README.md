Run from the luci-app-zerotier package directory:

```sh
sh tests/test_init.sh
python3 tests/test_hotplug.py
node tests/test_views.js
ucode -L "$PWD/tests/mocks" tests/test_rpc.uc
ucode -cdynlink=ubus -o /tmp/luci.zerotier.ucb root/usr/share/rpcd/ucode/luci.zerotier
```

The hotplug checks execute the actual add-event body with mocked UCI and services.
They cover dynamic UDP listener ports and preserve the subnet forwarding/NAT setup.
The RPC checks mock the ubus transport and execute the actual ucode plugin.
The view checks mock LuCI's form, RPC and DOM APIs and execute the actual views.
These checks do not replace testing rpcd and the LuCI pages in a running image.

The init checks use a temporary home and mock UCI. Set ZT_REAL_IDTOOL=1
to exercise an installed zerotier-idtool with a disposable identity.
