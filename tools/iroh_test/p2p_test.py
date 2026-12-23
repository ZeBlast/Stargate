"""Two test 'hubs' send a file over iroh, using only a relay we run.
Usage: p2p_test.py RELAY_URL SIZE_MB [--no-direct]
"""
import asyncio, hashlib, os, sys, time
import iroh

ALPN = b"stargate/friend/0"
RELAY = sys.argv[1]
SIZE = int(float(sys.argv[2]) * 1024 * 1024)
PIECE = 1024 * 1024

def paths(conn):
    out = []
    for p in conn.paths():
        out.append(("relay" if p.is_relay else "direct") + ("*" if p.is_selected else "") + " " + p.remote_addr)
    return out

async def make():
    b = iroh.EndpointBuilder()
    b.apply_minimal()                        # no n0 lookup service, no public relays
    b.relay_mode(iroh.RelayMode.custom_from_urls([RELAY]))
    b.alpns([ALPN])
    b.bind_addr("0.0.0.0:0")
    ep = await b.bind()
    await asyncio.wait_for(ep.online(), 20)
    return ep

async def receiver(ep, done):
    inc = await ep.accept_next()
    acc = await inc.accept()
    conn = await acc.connect()
    bi = await conn.accept_bi()
    recv, send = bi.recv(), bi.send()
    h = hashlib.sha256(); got = 0
    head = await recv.read_exact(40)
    size = int.from_bytes(head[:8], "big"); want = head[8:]
    while got < size:
        chunk = await recv.read(PIECE)
        if not chunk: break
        h.update(chunk); got += len(chunk)
    ok = h.digest() == want and got == size
    await send.write_all(b"OK" if ok else b"NO"); await send.finish()
    await asyncio.sleep(0.5)
    done.set_result((ok, got, paths(conn)))

async def main():
    a, b = await make(), await make()
    print("A", a.id().fmt_short(), "B", b.id().fmt_short())
    print("B addr (what a friend code could carry):", b.addr().relay_url(), b.addr().direct_addresses())
    done = asyncio.get_running_loop().create_future()
    rt = asyncio.create_task(receiver(b, done))
    # A only knows B's key and the relay: no addresses, like a friend code.
    target = iroh.EndpointAddr(b.id(), RELAY, [])
    t0 = time.time()
    conn = await a.connect(target, ALPN)
    print("connected in %.2fs, paths: %s" % (time.time() - t0, paths(conn)))
    bi = await conn.open_bi()
    send, recv = bi.send(), bi.recv()
    data = os.urandom(SIZE)
    await send.write_all(SIZE.to_bytes(8, "big") + hashlib.sha256(data).digest())
    t1 = time.time()
    for i in range(0, SIZE, PIECE):
        await send.write_all(data[i:i + PIECE])
        if i == 0 or i + PIECE >= SIZE:
            print("  sending, paths:", paths(conn))
    await send.finish()
    ans = await recv.read_to_end(10)
    dt = time.time() - t1
    ok, got, rpaths = await asyncio.wait_for(done, 60)
    print("answer", ans, "receiver ok", ok, "bytes", got, "%.1f MB/s" % (SIZE / dt / 1e6))
    print("final paths A:", paths(conn), "B:", rpaths)
    s = conn.stats(); print("udp tx bytes", s.udp_tx_bytes)
    await a.close(); await b.close()

asyncio.run(main())
