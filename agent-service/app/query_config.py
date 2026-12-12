"""Configuration shared with the read-only MCP process."""

from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class QueryMCPSettings(BaseSettings):
    """The read-only MCP process has neither database nor model credentials."""

    model_config = SettingsConfigDict(
        env_prefix="AGENT_", extra="ignore", hide_input_in_errors=True
    )
    platform_base_url: str = "https://platform-service:8087"
    device_base_url: str = "https://device-service:8082"
    fault_base_url: str = "https://alarm-service:8083"
    workflow_base_url: str = "https://workflow-service:8084"
    service_key_file: str = "/run/secrets/agent-service-keys.json"
    service_ca_file: str = "/run/secrets/internal-ca.pem"
    internal_http_test_only: bool = False
    jwks_url: str
    jwks_ttl_seconds: int = Field(default=300, ge=5, le=600)
    http_timeout_seconds: float = Field(default=5, gt=0, le=30)
    tool_timeout_seconds: float = Field(default=10, gt=0, le=30)
    max_query_days: int = Field(default=31, ge=1, le=366)
    max_tool_result_chars: int = Field(default=24000, ge=2000, le=64000)

    @property
    def business_origins(self):
        return {
            "platform": self.platform_base_url.rstrip("/"),
            "device": self.device_base_url.rstrip("/"),
            "fault": self.fault_base_url.rstrip("/"),
            "workflow": self.workflow_base_url.rstrip("/"),
        }

    @model_validator(mode="after")
    def validate_query_configuration(self):
        for value in (*self.business_origins.values(), self.jwks_url):
            parsed = urlsplit(value)
            if (
                not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment
                or not (parsed.scheme == "https" or (
                    self.internal_http_test_only and parsed.scheme == "http"
                    and parsed.hostname in {"localhost", "127.0.0.1"}
                ))
            ):
                raise ValueError("MCP upstreams require fixed HTTPS origins; HTTP is loopback test-only")
        if any(urlsplit(value).path not in {"", "/"} for value in self.business_origins.values()):
            raise ValueError("Business service URLs must be fixed root origins")
        return self
