"""Delay traffic only inside the disposable PostgreSQL service's network namespace."""

import asyncio


async def relay(reader, writer):
    try:
        while data := await reader.read(65536):
            await asyncio.sleep(0.0025)
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


async def connect(client, reply):
    upstream, send = await asyncio.open_connection("127.0.0.1", 5433)
    await asyncio.gather(relay(client, send), relay(upstream, reply))


async def main():
    async with await asyncio.start_server(connect, "0.0.0.0", 5432) as server:
        await server.serve_forever()


asyncio.run(main())
