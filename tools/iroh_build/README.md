# Stargate's build of iroh's Python library

The published `iroh` package (2.0.0 on PyPI, built from iroh-ffi v2.0.0, iroh 1.7.0) trusts only
the public web's certificate authorities for relays, so a hub can't use a friend's relay that has
its own certificate. `relay-trust-roots.patch` adds one method:

    builder.relay_trust_roots(pem_text)   # trust only these CA certificates for relays

It calls iroh's own `CaTlsConfig::custom_roots`, which iroh already supports in Rust; nothing else
changes. Connections between hubs are still authenticated by the hubs' own keys.

`.github/workflows/iroh-library.yml` builds wheels for Windows x64, macOS (Apple silicon and Intel)
and Linux (x64, arm64) from iroh-ffi pinned by commit, plus this patch. It runs only when started
by hand or when these files change, and keeps the wheels as run artifacts. Not run yet.

Local build (Linux): `git clone https://github.com/n0-computer/iroh-ffi && cd iroh-ffi &&
git checkout ea9c213ac66d898a4c650c8ae6194ad2a6ed8ccb && git apply relay-trust-roots.patch &&
pip install maturin==1.17.0 && maturin build --release`.

The relay certificate must not come from the hub's phone CA: that CA may only vouch for
home-network addresses, and a relay for friends sits at a public address. Use a separate CA
for the relay and put it in the friend code.

## The relay program

Relay for friends runs `iroh-relay` 1.7.0, iroh's own relay, unchanged. The same workflow builds it
for each platform (`cargo install iroh-relay --version 1.7.0 --features server --locked`). The hub
looks for it in `tools/bin/` (iroh-relay, or iroh-relay.exe on Windows), then on PATH; or set
`friends.relay.binary` in config.json.
