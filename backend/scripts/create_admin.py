from __future__ import annotations

import asyncio
import getpass

from sqlalchemy import func, select, text

from backend.app.core.security import hash_password
from backend.app.db.session import AsyncSessionFactory, engine
from backend.app.models.user import User


async def create_admin() -> None:
    email = input("Admin email: ").strip().lower()

    local, separator, domain = email.partition("@")
    if (
        not separator
        or not local
        or not domain
        or "@" in domain
        or "." not in domain
        or domain.startswith(".")
        or domain.endswith(".")
        or len(email) > 320
    ):
        raise ValueError("Enter a valid email address.")

    password = getpass.getpass("Admin password (minimum 12 characters): ")
    confirmation = getpass.getpass("Confirm admin password: ")

    if password != confirmation:
        raise ValueError("Passwords do not match.")

    # Hash before opening the transaction.
    password_hash = hash_password(password)

    async with AsyncSessionFactory() as session:
        async with session.begin():
            # Serialize provisioning attempts (PostgreSQL transaction lock).
            await session.execute(
                text("SELECT pg_advisory_xact_lock(741852963)")
            )

            user_count = await session.scalar(
                select(func.count()).select_from(User)
            )

            if user_count:
                raise RuntimeError(
                    "The users table is not empty. Initial admin provisioning is disabled."
                )

            user = User(
                email=email,
                password_hash=password_hash,
                role="admin",
                is_active=True,
            )
            session.add(user)
            await session.flush()

    print(f"Admin account created successfully for {email}.")


async def main() -> None:
    try:
        await create_admin()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
