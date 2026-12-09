import os
from pathlib import Path
from typing import List, Optional
import yaml
from pydantic import BaseModel, Field

class ApiKeysConfig(BaseModel):
    deepgram: str = ""
    gemini: str = ""

class AiConfig(BaseModel):
    model: str = "gemini-2.5-flash"
    fallback_model: str = "gemini-2.5-pro"
    temperature: float = 0.4
    max_tokens: int = 2048
    system_prompt: str = "You are an expert interview coach assisting a candidate."

class DeepgramConfig(BaseModel):
    model: str = "nova-2"
    language: str = "en"
    smart_format: bool = True
    punctuate: bool = True
    diarize: bool = True
    interim_results: bool = True
    endpointing: int = 300
    utterance_end_ms: int = 1000

class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8420
    ssl_enabled: bool = True
    cors_origins: List[str] = Field(default_factory=lambda: ["*"])

class DiscoveryConfig(BaseModel):
    enabled: bool = True
    service_name: str = "SyncHub"
    service_type: str = "_syslink._tcp.local."

class DatabaseConfig(BaseModel):
    engine: str = "duckdb"
    path: str = "./data/cracker.duckdb"

class OverlayConfig(BaseModel):
    opacity: float = 0.30
    font_size: int = 16
    text_color: str = "#10B981"
    background_color: str = "#0F172A"
    hotkey: str = "cmd+shift+space"
    process_name: str = "SystemUIHelper"

class AdminConfig(BaseModel):
    password: str = "root"

class AppConfig(BaseModel):
    api_keys: ApiKeysConfig = Field(default_factory=ApiKeysConfig)
    ai: AiConfig = Field(default_factory=AiConfig)
    deepgram: DeepgramConfig = Field(default_factory=DeepgramConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    admin: AdminConfig = Field(default_factory=AdminConfig)
    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    overlay: OverlayConfig = Field(default_factory=OverlayConfig)

_CONFIG: Optional[AppConfig] = None

def get_config_path() -> Path:
    current_dir = Path(__file__).resolve().parent
    workspace_root = current_dir.parent
    return workspace_root / "config.yaml"

def load_config(force_reload: bool = False) -> AppConfig:
    global _CONFIG
    import sys
    if _CONFIG is not None and not force_reload:
        if "--no-ssl" in sys.argv:
            _CONFIG.server.ssl_enabled = False
        elif "--ssl" in sys.argv:
            _CONFIG.server.ssl_enabled = True
        return _CONFIG

    config_path = get_config_path()
    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
                _CONFIG = AppConfig(**data)
                if "--no-ssl" in sys.argv:
                    _CONFIG.server.ssl_enabled = False
                elif "--ssl" in sys.argv:
                    _CONFIG.server.ssl_enabled = True
                return _CONFIG
        except Exception as e:
            print(f"[Config] Error loading {config_path}: {e}. Using default config.")
    
    _CONFIG = AppConfig()
    if "--no-ssl" in sys.argv:
        _CONFIG.server.ssl_enabled = False
    elif "--ssl" in sys.argv:
        _CONFIG.server.ssl_enabled = True
    return _CONFIG
