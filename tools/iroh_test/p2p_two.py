"""p2p_two.py recv RELAY IDFILE  |  p2p_two.py send RELAY IDFILE SIZE_MB"""
import asyncio, hashlib, os, sys, time
import iroh
if os.environ.get("IROH_TRACE"): iroh.set_log_level(iroh.LogLevel.TRACE)
ALPN = b"stargate/friend/0"; PIECE = 1024 * 1024
mode, RELAY, IDFILE = sys.argv[1:4]
def paths(c): return [("relay" if p.is_relay else "direct") + ("*" if p.is_selected else "") + " " + p.remote_addr for p in c.paths()]
async def make():
    b = iroh.EndpointBuilder(); b.apply_minimal()
    b.relay_mode(iroh.RelayMode.custom_from_urls([RELAY])); b.alpns([ALPN]); b.bind_addr("0.0.0.0:0")
    if os.environ.get("RELAY_CA"): b.relay_trust_roots(open(os.environ["RELAY_CA"]).read())
    if os.environ.get("SECRET_HEX"): b.secret_key(bytes.fromhex(os.environ["SECRET_HEX"]))
    ep = await b.bind(); await asyncio.wait_for(ep.online(), 20)
    ext = os.environ.get("EXTERNAL_IP")
    if ext:
        for sa in ep.bound_sockets():
            if sa.startswith("0.0.0.0:"): await ep.add_external_addr(ext + ":" + sa.split(":")[1])
    return ep
async def recv():
    ep = await make()
    print("recv addr", ep.addr().relay_url(), ep.addr().direct_addresses(), flush=True)
    open(IDFILE, "w").write(str(ep.id()))
    conn = await (await (await ep.accept_next()).accept()).connect()
    bi = await conn.accept_bi(); r, s = bi.recv(), bi.send()
    head = await r.read_exact(40); size = int.from_bytes(head[:8], "big")
    h = hashlib.sha256(); got = 0
    while got < size:
        c = await r.read(PIECE)
        if not c: break
        h.update(c); got += len(c)
    ok = h.digest() == head[8:] and got == size
    await s.write_all(b"OK" if ok else b"NO"); await s.finish(); await asyncio.sleep(1)
    print("recv ok", ok, got, paths(conn), flush=True); await ep.close()
async def send(mb):
    ep = await make()
    print("send addr", ep.addr().relay_url(), ep.addr().direct_addresses(), flush=True)
    tid = iroh.EndpointId.from_string(open(IDFILE).read().strip())
    conn = await ep.connect(iroh.EndpointAddr(tid, RELAY, []), ALPN)
    print("connected, paths", paths(conn), flush=True)
    for k in range(12):
        await asyncio.sleep(1); print("  t+%ds" % (k+1), paths(conn), flush=True)
    size = int(mb * 1024 * 1024); data = os.urandom(size)
    bi = await conn.open_bi(); s, r = bi.send(), bi.recv()
    await s.write_all(size.to_bytes(8, "big") + hashlib.sha256(data).digest())
    t = time.time(); last = 0
    for i in range(0, size, PIECE):
        await s.write_all(data[i:i + PIECE])
        if time.time() - last > 1: print("  %3d MB  %s" % (i // PIECE, paths(conn)), flush=True); last = time.time()
    await s.finish(); ans = await r.read_to_end(10); dt = time.time() - t
    print("send answer", ans, "%.1f MB/s" % (size / dt / 1e6), "final", paths(conn), flush=True)
    await asyncio.sleep(3); print("after 3s", paths(conn), flush=True); await ep.close()
asyncio.run(recv() if mode == "recv" else send(float(sys.argv[4])))
