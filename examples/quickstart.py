"""Print ten contacts. Run with: HUBSPOT_TOKEN=... uv run python examples/quickstart.py"""

import asyncio
import os

from hubwise import AsyncClient, Contact


async def main() -> None:
    async with AsyncClient(os.environ["HUBSPOT_TOKEN"]) as hs:
        async for contact in hs.objects(Contact).search(Contact.email.is_known(), limit=10):
            print(contact.id, contact.email, contact.firstname)


if __name__ == "__main__":
    asyncio.run(main())
