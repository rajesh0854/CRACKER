import socket
import io
import base64
from typing import List, Dict
import qrcode

def get_local_ip() -> str:
    """Returns the primary non-loopback LAN IPv4 address (e.g. 192.168.x.x or 10.x.x.x)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Does not actually send packets, just finds routing interface
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

def get_all_interfaces() -> List[Dict[str, str]]:
    """Returns all available network IP addresses."""
    interfaces = []
    primary = get_local_ip()
    interfaces.append({"type": "Primary LAN", "ip": primary})
    
    try:
        hostname = socket.gethostname()
        for ip in socket.gethostbyname_ex(hostname)[2]:
            if ip != primary and not ip.startswith("127."):
                interfaces.append({"type": "Alternative", "ip": ip})
    except Exception:
        pass
        
    return interfaces

def generate_qr_base64(url: str) -> str:
    """Generates a base64 encoded PNG data URI of a QR code pointing to url."""
    try:
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=8,
            border=2,
        )
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f"data:image/png;base64,{b64}"
    except Exception as e:
        print(f"[QR Warning] Failed to generate PNG QR: {e}")
        return ""
