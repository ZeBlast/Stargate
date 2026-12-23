# iroh test (not part of Stargate yet)

Throwaway scripts from testing iroh for hub-to-hub transfers, Dec 23, 2026.
Nothing here is used by the hub.

- `p2p_test.py RELAY_URL SIZE_MB`: two endpoints in one process send a file through a relay we run.
- `p2p_two.py recv|send RELAY_URL IDFILE [SIZE_MB]`: the same, as two processes (set EXTERNAL_IP to tell iroh the hub's public address).
- `natnet.py up|down`: Linux network namespaces with two masquerading "home routers" (needs root, pyroute2).
- `make_certs.py OUTDIR`: a CA with Stargate's name constraints, and relay certificates.
- `relay-plain.toml`, `relay-tls.toml`: iroh-relay 1.7.0 configs (`cargo install iroh-relay --version 1.7.0 --features server`).

Results are in the task notes; in short: iroh's Python package (2.0.0, iroh 1.7.0) works with only our own relay and
iroh's own services off, but it trusts only the public web's certificate authorities for the relay, so a
relay with a Stargate certificate is refused. A plain-HTTP relay works, but then a hub can't learn its own
public address from the relay, so connections stay relayed unless the hub is told its address another way.
