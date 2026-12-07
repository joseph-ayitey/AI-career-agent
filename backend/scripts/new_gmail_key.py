"""Print a new key for GMAIL_TOKEN_KEY. Keep it only in the server's secrets."""

from cryptography.fernet import Fernet

print(Fernet.generate_key().decode())
