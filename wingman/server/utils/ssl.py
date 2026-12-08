import os
import ipaddress
import datetime
from pathlib import Path
from typing import Tuple, List
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from server.utils.network import get_local_ip, get_all_interfaces

def ensure_ssl_certificates() -> Tuple[Path, Path]:
    """
    Ensures self-signed SSL certificates exist in data/certs/
    with Subject Alternative Names (SAN) for localhost and the local LAN IP.
    Returns (cert_path, key_path).
    """
    root_dir = Path(__file__).resolve().parent.parent.parent
    certs_dir = root_dir / "data" / "certs"
    certs_dir.mkdir(parents=True, exist_ok=True)

    cert_path = certs_dir / "cert.pem"
    key_path = certs_dir / "key.pem"

    if cert_path.exists() and key_path.exists():
        return cert_path, key_path

    print("[SSL] Generating local self-signed SSL certificate with SAN...")

    # Generate RSA private key
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "CRACKER Local SSL"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "CRACKER Development"),
    ])

    # Build SAN entries (localhost + 127.0.0.1 + local LAN IP)
    san_entries: List[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]

    lan_ip = get_local_ip()
    if lan_ip and lan_ip != "127.0.0.1":
        try:
            san_entries.append(x509.IPAddress(ipaddress.ip_address(lan_ip)))
        except ValueError:
            pass

    for iface in get_all_interfaces():
        ip_str = iface.get("ip")
        if ip_str and ip_str != "127.0.0.1" and ip_str != lan_ip:
            try:
                san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_str)))
            except ValueError:
                pass

    san_extension = x509.SubjectAlternativeName(san_entries)

    # Build certificate valid for 1 year
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(san_extension, critical=False)
        .sign(key, hashes.SHA256())
    )

    # Write private key
    with open(key_path, "wb") as f:
        f.write(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )

    # Write certificate
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))

    print(f"[SSL] Created self-signed certificate: {cert_path}")
    print(f"[SSL] Created private key:             {key_path}")
    return cert_path, key_path
