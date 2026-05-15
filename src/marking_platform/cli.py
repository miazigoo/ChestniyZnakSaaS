import argparse
import asyncio

from sqlalchemy import select

from marking_platform.database import AsyncSessionLocal, init_db
from marking_platform.models import Organization, OrganizationUser, User
from marking_platform.security import hash_secret
from marking_platform.services.audit import audit_sink


async def create_superadmin(login: str, password: str, email: str | None) -> None:
    await init_db()
    async with AsyncSessionLocal() as session:
        existing = await session.scalar(select(User).where(User.login == login))
        if existing is not None:
            raise SystemExit(f"User {login!r} already exists")
        organization = Organization(type="platform", name="Platform Administration")
        user = User(
            login=login,
            email=email,
            password_hash=hash_secret(password),
            email_verified=bool(email),
        )
        session.add_all([organization, user])
        await session.flush()
        session.add(
            OrganizationUser(
                organization_id=organization.id,
                user_id=user.id,
                role="platform_super_admin",
            )
        )
        await audit_sink.record(
            session,
            organization_id=organization.id,
            actor_user_id=user.id,
            action="admin.superadmin_created",
            object_type="user",
            object_id=user.id,
        )
        await session.commit()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m marking_platform.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create_admin = subparsers.add_parser("create-superadmin")
    create_admin.add_argument("--login", required=True)
    create_admin.add_argument("--password", required=True)
    create_admin.add_argument("--email")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "create-superadmin":
        asyncio.run(create_superadmin(args.login, args.password, args.email))


if __name__ == "__main__":
    main()
