import socket
import threading
from typing import Optional
from zeroconf import IPVersion, ServiceInfo, Zeroconf
from server.config import load_config
from server.utils.network import get_local_ip

class ServiceBroadcaster:
    def __init__(self):
        self.zeroconf: Optional[Zeroconf] = None
        self.service_info: Optional[ServiceInfo] = None
        self.config = load_config()

    def start(self, port: int):
        if not self.config.discovery.enabled:
            return
        threading.Thread(target=self._register_blocking, args=(port,), daemon=True).start()

    def _register_blocking(self, port: int):
        try:
            self.config = load_config()
            local_ip = get_local_ip()
            ip_bytes = socket.inet_aton(local_ip)
            
            service_type = self.config.discovery.service_type
            if not service_type.endswith("."):
                service_type += "."

            service_name = f"{self.config.discovery.service_name}.{service_type}"
            
            proto = "https" if self.config.server.ssl_enabled else "http"
            desc = {
                "version": "1.0.0",
                "path": "/",
                "name": "SyncHub",
                "proto": proto,
                "port": str(port),
            }

            self.service_info = ServiceInfo(
                type_=service_type,
                name=service_name,
                addresses=[ip_bytes],
                port=port,
                properties=desc,
                server=f"{socket.gethostname().split('.')[0]}.local.",
            )

            self.zeroconf = Zeroconf(ip_version=IPVersion.V4Only)
            self.zeroconf.register_service(self.service_info)
            print(f"[Discovery] mDNS service registered: {service_name} at {local_ip}:{port}")
        except Exception as e:
            print(f"[Discovery] Warning: Failed to register mDNS service: {e}")

    def stop(self):
        if self.zeroconf and self.service_info:
            try:
                self.zeroconf.unregister_service(self.service_info)
                self.zeroconf.close()
                print("[Discovery] mDNS service unregistered.")
            except Exception as e:
                print(f"[Discovery] Error shutting down Zeroconf: {e}")
            finally:
                self.zeroconf = None
                self.service_info = None

broadcaster = ServiceBroadcaster()
