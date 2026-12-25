# generate_vapid_keys.py — run once, then delete
import base64
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02 as Vapid

v = Vapid()
v.generate_keys()

public_bytes = v.public_key.public_bytes(
    encoding=serialization.Encoding.X962,
    format=serialization.PublicFormat.UncompressedPoint,
)
public_b64url = base64.urlsafe_b64encode(public_bytes).rstrip(b"=").decode()

print("VAPID_PUBLIC_KEY =", public_b64url)
print()
print("VAPID_PRIVATE_KEY =")
print(v.private_pem().decode())