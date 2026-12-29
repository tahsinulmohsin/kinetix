from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_host: str = "0.0.0.0"
    app_port: int = 8090
    db_path: str = "/app/data/netmon.db"
    static_dir: str = "/app/static"

    admin_user: str = "admin"
    admin_password: str = "changeme-netmon"
    session_secret: str = "dev-insecure-secret-change-in-env"
    session_ttl_sec: int = 60 * 60 * 24 * 7

    lan_interface: str = "enp1s0"
    lan_subnet: str = "192.168.31.0/24"
    gateway_ip: str = "192.168.31.1"

    adguard_url: str = "http://127.0.0.1:8080"
    adguard_user: str = ""
    adguard_pass: str = ""
    adguard_poll_sec: int = 4

    router_provider: str = "miwifi"
    router_url: str = "http://192.168.31.1"
    router_username: str = ""
    router_password: str = ""
    router_wan_iface: str = ""
    router_snmp_community: str = "public"
    bandwidth_poll_sec: int = 2
    wan_capacity_mbps: int = 200

    discovery_interval_sec: int = 300
    ping_interval_sec: int = 15
    docker_poll_sec: int = 20
    metrics_retention_days: int = 7
    alert_failure_threshold: int = 3

    docker_socket: str = "/var/run/docker.sock"


settings = Settings()
