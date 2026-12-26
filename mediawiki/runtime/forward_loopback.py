#!/usr/bin/env python3
"""Forward a port of this container's loopback address to another host.

    forward_loopback.py <port> <target IPv4 address>

Started by entrypoint.sh for an identity provider whose name ends in .localhost:
libcurl sends every such name to 127.0.0.1 and ignores /etc/hosts. Bytes are passed on
unread, so TLS stays between the wiki and the provider.
"""

import asyncio
import sys


async def _pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()
    except OSError:
        writer.close()


async def main(port: int, target: str) -> None:
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            upstream = await asyncio.wait_for(asyncio.open_connection(target, port), 10)
        except (OSError, asyncio.TimeoutError) as exc:
            print(f"papaia-mediawiki: {target}:{port}: {exc!r}", file=sys.stderr, flush=True)
            writer.close()
            return
        try:
            await asyncio.gather(_pump(reader, upstream[1]), _pump(upstream[0], writer))
        finally:
            upstream[1].close()
            writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", port)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), sys.argv[2]))
