from dotenv import load_dotenv

load_dotenv()

import argparse
import os
from getpass import getpass

import uvicorn
from sqlalchemy.exc import IntegrityError

from db import USERNAME_MAX_LENGTH, SessionLocal
from repos import create_user
from services.worker_hub import WORKER_MAX_MESSAGE_BYTES
from utils import PASSWORD_MAX_BYTES, get_logger, hash_password

logger = get_logger(__name__)

# Address the HTTP API listens on
SERVER_HOST = os.getenv("SERVER_HOST", "127.0.0.1")
SERVER_PORT = int(os.getenv("SERVER_PORT", 8060))
# Shortest password create-user accepts
PASSWORD_MIN_LENGTH = 8


def create_dashboard_user(username: str) -> bool:
    """Prompt for a password twice and store the user; False on any refusal."""
    username = username.strip()
    if not username or len(username) > USERNAME_MAX_LENGTH:
        logger.error(f"Username must be 1 to {USERNAME_MAX_LENGTH} characters")
        return False

    password = getpass("Password: ")
    if password != getpass("Repeat password: "):
        logger.error("Passwords do not match")
        return False
    if len(password) < PASSWORD_MIN_LENGTH:
        logger.error(f"Password must be at least {PASSWORD_MIN_LENGTH} characters")
        return False
    if len(password.encode()) > PASSWORD_MAX_BYTES:
        logger.error(f"Password must be at most {PASSWORD_MAX_BYTES} bytes")
        return False

    with SessionLocal() as session:
        try:
            create_user(session, username, hash_password(password))
        except IntegrityError:
            logger.error(f"User {username} already exists")
            return False
    logger.info(f"Created user {username}")
    return True


def main():
    parser = argparse.ArgumentParser(description="Scraper manager server")

    parser.add_argument(
        "--serve",
        "-s",
        action="store_true",
        help="Start the HTTP API server",
    )

    parser.add_argument(
        "--create-user",
        "-cu",
        metavar="USERNAME",
        help="Create a dashboard user, prompts for the password",
    )

    parser.add_argument(
        "--api-docs",
        action="store_true",
        help="Regenerate the API reference in docs/ from the code",
    )

    args = parser.parse_args()

    if args.api_docs:
        from api_docs import write_api_docs

        for path in write_api_docs():
            logger.info(f"Wrote {path.name}")
    elif args.create_user:
        if not create_dashboard_user(args.create_user):
            raise SystemExit(1)
    elif args.serve:
        logger.info(f"Starting server on {SERVER_HOST}:{SERVER_PORT}")
        uvicorn.run(
            "app:app",
            host=SERVER_HOST,
            port=SERVER_PORT,
            ws_max_size=WORKER_MAX_MESSAGE_BYTES,
        )
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
