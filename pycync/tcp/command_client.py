"""
The proverbial "beating heart" of the Cync client.
This client listens for device state changes and updates them accordingly, and also handles sending all device action commands.
"""

from __future__ import annotations

import ssl
from typing import TYPE_CHECKING

import asyncio
import logging

from .packet import MessageType, ParsedMessage, PipeCommandCode
from .tcp_manager import TcpManager
from pycync.devices.controllable import CyncControllable
from pycync.exceptions import NoHubConnectedError, CyncError
from pycync.devices.capabilities import CyncCapability
from pycync.devices import device_storage
from pycync.user import User

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pycync.devices import CyncDevice
    from pycync.devices.groups import CyncHome


class CommandClient:
    _LOGGER = logging.getLogger(__name__)

    def __init__(self, user: User):
        self._user = user

        self._device_statuses_updated = False
        self._tcp_manager: TcpManager = None

    def start_connection(self, ssl_context: ssl.SSLContext = None, ssl_context_no_verify: ssl.SSLContext = None):
        self._tcp_manager = TcpManager(self._user, self.on_message_received, ssl_context, ssl_context_no_verify)

    async def on_message_received(self, parsed_message: ParsedMessage):
        match parsed_message.message_type:
            case MessageType.LOGIN.value:
                await self.probe_devices()
            case MessageType.PROBE.value if parsed_message.version != 0:
                devices_in_home = device_storage.get_associated_home_devices(self._user.user_id,
                                                                             parsed_message.device_id)
                device = next(device for device in devices_in_home if device.device_id == parsed_message.device_id)
                device.set_wifi_connected(True)
                self._device_statuses_updated = True
            case MessageType.SYNC.value:
                await self._send_update_to_listener(parsed_message.data)
            case MessageType.PIPE.value:
                if parsed_message.command_code == PipeCommandCode.QUERY_DEVICE_STATUS_PAGES.value:
                    updated_devices: dict[str, CyncDevice] = parsed_message.data
                    for device in device_storage.get_flattened_devices(self._user.user_id):
                        device.is_online = device.unique_id in updated_devices
                    await self._send_update_to_listener(parsed_message.data)

    async def probe_devices(self):
        await self._tcp_manager.probe_devices(device_storage.get_flattened_devices(self._user.user_id))

    async def update_mesh_devices(self):
        """Get new device state."""
        homes_for_user = device_storage.get_user_homes(self._user.user_id)

        hub_devices: list[CyncDevice] = []
        for home in homes_for_user:
            hub_device = await self._fetch_hub_device(home)
            hub_devices.append(hub_device)

        await self._tcp_manager.update_mesh_devices(hub_devices)

    async def set_power_state(self, controllable: CyncControllable, is_on: bool):
        """Set device(s) to either on or off."""
        associated_home = device_storage.get_home_by_id(self._user.user_id, controllable.parent_home_id)
        await self._send_via_all_hubs(
            associated_home, lambda hub: self._tcp_manager.set_power_state(hub, controllable.mesh_reference_id, controllable.mesh_group_id, is_on))

    async def set_brightness(self, controllable: CyncControllable, brightness: int):
        """Sets the brightness. Must be between 0 and 100 inclusive."""
        if brightness < 0 or brightness > 100:
            raise CyncError("Brightness must be between 0 and 100 inclusive")

        associated_home = device_storage.get_home_by_id(self._user.user_id, controllable.parent_home_id)
        await self._send_via_all_hubs(
            associated_home, lambda hub: self._tcp_manager.set_brightness(hub, controllable.mesh_reference_id, brightness))

    async def set_color_temp(self, controllable: CyncControllable, color_temp: int):
        """
        Sets the color temperature. Must be between 1 and 100 inclusive.
        1 represents the most "blue" and 100 represents the most "orange".
        """
        if color_temp < 1 or color_temp > 100:
            raise CyncError("Color temperature must be between 1 and 100 inclusive.")

        associated_home = device_storage.get_home_by_id(self._user.user_id, controllable.parent_home_id)
        await self._send_via_all_hubs(
            associated_home, lambda hub: self._tcp_manager.set_color_temp(hub, controllable.mesh_reference_id, color_temp))

    async def set_rgb(self, controllable: CyncControllable, rgb: tuple[int, int, int]):
        """Sets the RGB color. Each color must be between 0 and 255 inclusive."""
        if rgb[0] > 255 or rgb[1] > 255 or rgb[2] > 255:
            raise CyncError("Each RGB value must be between 0 and 255 inclusive")

        associated_home = device_storage.get_home_by_id(self._user.user_id, controllable.parent_home_id)
        await self._send_via_all_hubs(
            associated_home, lambda hub: self._tcp_manager.set_rgb(hub, controllable.mesh_reference_id, rgb))

    async def set_combo(self, controllable: CyncControllable, is_on: bool, brightness: int, color_temp: int | None = None, rgb: tuple[int, int, int] | None = None):
        if brightness < 0 or brightness > 100:
            raise CyncError("Brightness must be between 0 and 100 inclusive")

        if color_temp is not None and (color_temp < 1 or color_temp > 100):
            raise CyncError("Color temperature must be between 1 and 100 inclusive.")

        if rgb is not None and (rgb[0] > 255 or rgb[1] > 255 or rgb[2] > 255):
            raise CyncError("Each RGB value must be between 0 and 255 inclusive")

        associated_home = device_storage.get_home_by_id(self._user.user_id, controllable.parent_home_id)
        await self._send_via_all_hubs(
            associated_home, lambda hub: self._tcp_manager.set_combo(hub, controllable.mesh_reference_id, is_on, brightness, color_temp, rgb))

    async def shut_down(self):
        await self._tcp_manager.shut_down()

    async def _send_update_to_listener(self, updated_data: dict[str, CyncDevice]):
        callback = device_storage.get_user_device_callback(self._user.user_id)
        if callback is not None:
            if asyncio.iscoroutinefunction(callback):
                await callback(updated_data)
            else:
                callback(updated_data)

    async def _send_via_all_hubs(self, home: CyncHome, send: Callable[[CyncDevice], Awaitable[None]]) -> None:
        """
        Send one mesh command through every connected hub in a home, best-effort.

        A mesh command sets an absolute state, so sending it through each hub is safe and adds the
        redundancy a single hub cannot: a hub reaches only the part of the Bluetooth mesh within its
        range, so a command sent through one hub may silently never arrive. Every hub is attempted
        even if an earlier one fails, and the error is raised only when no hub accepted the command,
        so one unreachable hub does not block the others.

        A send returning only means the command reached that hub's transport, not that a device
        acted, and all hubs share one TCP connection, so a transport-level failure can affect the
        whole set. Partial delivery is not reported back: confirm a change from the device state in
        the following status page, not from this call returning.
        """
        hubs = await self._fetch_hub_devices(home)
        errors: list[Exception] = []
        delivered = 0
        for hub in hubs:
            try:
                await send(hub)
                delivered += 1
            except Exception as error:  # best-effort: a failed hub must not stop the others
                errors.append(error)
                self._LOGGER.warning("Command to hub %s failed: %s", hub.name, error)
        if delivered == 0 and errors:
            raise errors[0]

    async def _fetch_hub_devices(self, home: CyncHome) -> list[CyncDevice]:
        """
        Every Wi-Fi connected hub in a home, for sending a command.
        A hub only reaches the part of the Bluetooth mesh within its range, and the first connected hub is not
        necessarily near the target device, so a command sent through one hub can silently never arrive. Mesh
        commands set an absolute state, so sending one through several hubs is safe.
        """
        first = await self._fetch_hub_device(home)
        hubs = [device for device in home.get_flattened_device_list()
                if CyncCapability.CAN_ACT_AS_WIFI_PROXY in device.capabilities and device.wifi_connected]
        if first not in hubs:
            hubs.insert(0, first)
        self._LOGGER.debug("Sending command via hubs: %s", [hub.name for hub in hubs])
        return hubs

    async def _fetch_hub_device(self, home: CyncHome) -> CyncDevice:
        """
        Fetches an eligible 'hub device' from a given home.
        A hub device is a device that is actively connected to Wi-Fi, and can act as a proxy into the Bluetooth mesh.
        """

        while not self._device_statuses_updated:
            await asyncio.sleep(1)
            self._LOGGER.debug("Awaiting probe initialization before fetching hub.")

        hub_device = next((device for device in home.get_flattened_device_list() if
                           device.wifi_connected and CyncCapability.CAN_ACT_AS_WIFI_PROXY in device.capabilities), None)
        if hub_device is None:
            raise NoHubConnectedError

        return hub_device
