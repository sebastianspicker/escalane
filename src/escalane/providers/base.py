"""Base connector class for external service integrations."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

# Total time for one provider call, response body included. httpx timeouts only
# limit each connect, read and write, so a slowly dripping answer would not end.
PROVIDER_CALL_TIMEOUT_SECONDS = 30.0


class ProviderPermanentError(RuntimeError):
    """A provider or its settings cannot do this; trying again would not help."""


class ProviderTemporaryError(RuntimeError):
    """A provider rejected a call for a reason that may pass, so it can be retried."""


@dataclass(frozen=True)
class BaseConnectorConfig:
    """Base configuration for connectors.

    Attributes:
        enabled: Whether the connector is active
        base_url: Base URL for the external service
        api_key: API key for authentication (if applicable)
    """

    enabled: bool = False
    base_url: str = ""
    api_key: str = ""


class BaseConnector:
    """Abstract base class for external service connectors.

    Provides common functionality:
    - HTTP client management
    - Header construction
    - Enabled state checking

    Retry ownership belongs to the worker.  A connector call deliberately
    performs one provider request so a retrying worker cannot multiply
    externally visible deliveries.
    """

    def __init__(self, http: httpx.AsyncClient, config: BaseConnectorConfig) -> None:
        """Initialize the connector.

        Args:
            http: Async HTTP client instance
            config: Connector configuration
        """
        self._http = http
        self._cfg = config

    @property
    def config(self) -> BaseConnectorConfig:
        """Access the connector configuration.

        Returns:
            The connector's configuration object
        """
        return self._cfg

    def enabled(self) -> bool:
        """Check if the connector is enabled and properly configured.

        Returns:
            True if the connector can make requests
        """
        return self._cfg.enabled and bool(self._cfg.base_url)

    def _headers(self) -> dict[str, str]:
        """Build default headers for requests.

        Override this method to add custom headers.

        Returns:
            Dictionary of HTTP headers
        """
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._cfg.api_key:
            headers["Authorization"] = f"Bearer {self._cfg.api_key}"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Make one HTTP request.

        Args:
            method: HTTP method (GET, POST, PUT, etc.)
            path: URL path (appended to base_url)
            json: JSON body for the request
            headers: Additional headers (merged with default headers)

        Returns:
            HTTP response

        Raises:
            httpx.HTTPStatusError: If the response status is not successful
            httpx.RequestError: If the request fails
            TimeoutError: If the whole call exceeds PROVIDER_CALL_TIMEOUT_SECONDS
        """
        if not self.enabled():
            raise ProviderPermanentError("Connector is not enabled")

        url = f"{self._cfg.base_url}{path}"
        merged_headers = {**self._headers(), **(headers or {})}

        async with asyncio.timeout(PROVIDER_CALL_TIMEOUT_SECONDS):
            response = await self._http.request(
                method,
                url,
                json=json,
                headers=merged_headers,
            )
        response.raise_for_status()
        return response

    async def _post(
        self,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Make one POST request.

        Args:
            path: URL path (appended to base_url)
            json: JSON body for the request
            headers: Additional headers (merged with default headers)

        Returns:
            HTTP response
        """
        return await self._request("POST", path, json=json, headers=headers)

    async def _put(
        self,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """Make one PUT request.

        Args:
            path: URL path (appended to base_url)
            json: JSON body for the request
            headers: Additional headers (merged with default headers)

        Returns:
            HTTP response
        """
        return await self._request("PUT", path, json=json, headers=headers)


class ZammadTicketConfig(Protocol):
    """Configuration fields required to build a Zammad ticket."""

    @property
    def group(self) -> str:
        """Return the default ticket group."""

    @property
    def priority_id_p0(self) -> int:
        """Return the provider priority for critical alarms."""

    @property
    def state_id_new(self) -> int:
        """Return the provider state for newly created tickets."""

    @property
    def customer(self) -> str:
        """Return the default ticket customer identifier."""


class ZammadTicketProvider(Protocol):
    """The narrow Zammad contract used by notification dispatch."""

    @property
    def config(self) -> ZammadTicketConfig:
        """Return ticket-creation configuration."""

    def enabled(self) -> bool:
        """Return whether ticket delivery is available."""

    async def create_ticket(self, payload: dict[str, Any]) -> int:
        """Create one ticket and return its provider ID."""

    async def add_internal_note(self, ticket_id: int, subject: str, body: str) -> None:
        """Add one private ticket note."""

    async def add_email_article(self, ticket_id: int, *, to: str, subject: str, body: str) -> None:
        """Send one outgoing email article on an existing ticket."""


class SmsProvider(Protocol):
    """The narrow SMS contract used by notification dispatch."""

    def enabled(self) -> bool:
        """Return whether SMS delivery is available."""

    async def send_sms(self, to: str, message: str) -> None:
        """Send one SMS message."""


class SignalGroupProvider(Protocol):
    """The narrow Signal contract used by notification dispatch."""

    def enabled(self) -> bool:
        """Return whether Signal delivery is available."""

    async def send_group_message(self, message: str, group_id: str | None = None) -> None:
        """Send one group message."""
