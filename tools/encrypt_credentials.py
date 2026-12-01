"""
Helper CLI to generate a Fernet key and encrypt sensitive credentials for .env.

Usage:
    python tools/encrypt_credentials.py --generate-key
    python tools/encrypt_credentials.py --key "<FERNET_KEY>" --secret "my-password"
"""

from __future__ import annotations

import argparse
from cryptography.fernet import Fernet


def main() -> int:
    parser = argparse.ArgumentParser(description="Encrypt credentials for Kodivian Progen Bot.")
    parser.add_argument("--generate-key", action="store_true", help="Generate a new Fernet key.")
    parser.add_argument("--key", type=str, help="Base64 Fernet key.")
    parser.add_argument("--secret", type=str, help="Plaintext secret to encrypt.")
    args = parser.parse_args()

    if args.generate_key:
        print(Fernet.generate_key().decode("utf-8"))
        return 0

    if not args.key or args.secret is None:
        parser.error("Provide --generate-key, or both --key and --secret.")

    token = Fernet(args.key.encode("utf-8")).encrypt(args.secret.encode("utf-8"))
    print(token.decode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
