"""Signal connector for group messaging.

This module provides integration with signal-cli-rest-api for sending
alarm notifications to Signal groups.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from escalane.providers.base import BaseConnector, BaseConnectorConfig, ProviderTemporaryError


@dataclass(frozen=True)
class SignalConfig(BaseConnectorConfig):
    """Configuration for Signal connector.

    Attributes:
        enabled: Whether Signal sending is enabled
        base_url: signal-cli-rest-api endpoint URL
        target_group_id: Default target group ID for messages
        sender_number: Registered signal-cli account number that sends messages
        send_path: API endpoint path for sending messages
    """

    enabled: bool = False
    base_url: str = ""
    target_group_id: str = ""
    sender_number: str = ""
    send_path: str = "/v2/send"


class SignalClient(BaseConnector):
    """Connector for Signal messaging integration.

    Provides methods for sending messages to Signal groups for alarm notifications.
    """

    def __init__(self, http: httpx.AsyncClient, config: SignalConfig) -> None:
        """Initialize the Signal connector.

        Args:
            http: Async HTTP client instance
            config: Signal configuration
        """
        super().__init__(http, config)
        self._signal_cfg = config

    async def send_group_message(self, message: str, group_id: str | None = None) -> None:
        """Send a message to a Signal group.

        Args:
            message: Message content
            group_id: Target group ID (uses default if not specified)

        Raises:
            ProviderTemporaryError: The bridge answered HTTP 400. It uses that status for
                every signal-cli error, including a lost connection to the Signal servers.
            httpx.HTTPStatusError: If the API request fails with another status
        """
        gid = group_id or self._signal_cfg.target_group_id
        payload = {
            "message": message,
            "number": self._signal_cfg.sender_number,
            "recipients": [gid],
        }
        try:
            await self._post(self._signal_cfg.send_path, json=payload)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != httpx.codes.BAD_REQUEST:
                raise
            raise ProviderTemporaryError("Signal bridge returned HTTP 400") from exc
