"""Three sensors per room.

- `sensor.heating_<room>_target`: the target the engine wants. The attributes
  say why, whether the valve has confirmed it, and whether the room is in
  observe or control mode.
- `sensor.heating_<room>_summary`: one readable line for a phone widget.
- `sensor.heating_<room>_demand_minutes`: a running total of minutes the room
  spent calling for heat, `total_increasing` so Home Assistant keeps
  long-term statistics.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_CONFIG_CHANGED, SIGNAL_UPDATED
from .engine import HeatingEngine
from .heating_core.demand import BASIS_INFERRED


def engine_device(entry_id: str) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, entry_id)}, name="Heating Engine", manufacturer="ha-heating-engine", model="heating_engine")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: Callable) -> None:
    engine: HeatingEngine = entry.runtime_data
    known: dict[str, list[SensorEntity]] = {}  # room id -> that room's sensors

    @callback
    def sync_rooms() -> None:
        wanted = {r.id: r for r in engine.config.rooms}
        new: list[SensorEntity] = []
        for rid, r in wanted.items():
            if rid in known:
                continue
            ents: list[SensorEntity] = [
                RoomTargetSensor(engine, entry.entry_id, rid, r.name),
                RoomSummarySensor(engine, entry.entry_id, rid, r.name),
                RoomDemandSensor(engine, entry.entry_id, rid, r.name),
            ]
            known[rid] = ents
            new.extend(ents)
        if new:
            async_add_entities(new)
        for rid in list(known):
            if rid not in wanted:
                for ent in known.pop(rid):
                    _remove_entity(hass, ent)

    sync_rooms()
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_CONFIG_CHANGED, sync_rooms))


@callback
def _remove_entity(hass: HomeAssistant, ent: Any) -> None:
    registry = er.async_get(hass)
    if ent.entity_id and registry.async_get(ent.entity_id) is not None:
        registry.async_remove(ent.entity_id)  # removes the entity from Home Assistant too
    else:
        hass.async_create_task(ent.async_remove(force_remove=True))


class RoomTargetSensor(SensorEntity):
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_icon = "mdi:thermostat"

    def __init__(self, engine: HeatingEngine, entry_id: str, room_id: str, room_name: str) -> None:
        self._engine = engine
        self.room_id = room_id
        self._attr_unique_id = f"{entry_id}_target_{room_id}"
        self._attr_name = f"Heating {room_name} target"
        self.entity_id = f"sensor.heating_{room_id}_target"
        self._attr_device_info = engine_device(entry_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self._refresh))

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        status = self._engine.rooms.get(self.room_id)
        return status.target if status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self._engine.rooms.get(self.room_id)
        if status is None:
            return {"room": self.room_id, "mode": None, "reason_text": None, "confirmed": False}
        return {
            "room": status.room_id,
            "room_name": status.room_name,
            "climate_entity": status.climate,
            "mode": status.mode,
            "rule": status.rule,
            "reason_code": status.reason_code,
            "reason_text": status.reason_text,
            "next_change": status.until.isoformat() if status.until else None,
            "confirmed": status.confirmed,
            "available": status.available,
            "current_setpoint": status.current_setpoint,
            "current_mode": status.current_mode,
            "current_temperature": status.current_temperature,
            "would_write": status.would_write,
            "pending_write": status.pending_write,
            "last_write": status.last_write.isoformat() if status.last_write else None,
            "problem": status.problem,
            "boost_until": status.boost_until.isoformat() if status.boost_until else None,
            "hvac_action": status.hvac_action,
            "hold_kind": status.hold.kind if status.hold else None,
            "hold_until": status.hold.until.isoformat() if status.hold and status.hold.until else None,
        }


class RoomSummarySensor(SensorEntity):
    """`sensor.heating_<room>_summary`: one readable line for a phone widget,
    such as "19° · Warm until 21:00". No unit and no attributes: it is text to
    show, worked out by `heating_core.summary` in the same words as the page."""

    _attr_should_poll = False
    _attr_icon = "mdi:radiator"

    def __init__(self, engine: HeatingEngine, entry_id: str, room_id: str, room_name: str) -> None:
        self._engine = engine
        self.room_id = room_id
        self._attr_unique_id = f"{entry_id}_summary_{room_id}"
        self._attr_name = f"Heating {room_name} summary"
        self.entity_id = f"sensor.heating_{room_id}_summary"
        self._attr_device_info = engine_device(entry_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self._refresh))

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        return self._engine.room_summary(self.room_id)

class RoomDemandSensor(SensorEntity):
    """`sensor.heating_<room>_demand_minutes`: minutes the room spent calling for
    heat, counted by `heating_core.demand` (`basis: inferred`, from the device's
    own reading). It only ever rises; the totals survive a restart."""

    _attr_should_poll = False
    _attr_icon = "mdi:radiator"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0

    def __init__(self, engine: HeatingEngine, entry_id: str, room_id: str, room_name: str) -> None:
        self._engine = engine
        self.room_id = room_id
        self._attr_unique_id = f"{entry_id}_demand_minutes_{room_id}"
        self._attr_name = f"Heating {room_name} demand minutes"
        self.entity_id = f"sensor.heating_{room_id}_demand_minutes"
        self._attr_device_info = engine_device(entry_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self._refresh))

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> float:
        return round(self._engine.demand.minutes(self.room_id), 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        since = self._engine.demand.since.get(self.room_id)
        return {
            "basis": BASIS_INFERRED,
            "since": since.isoformat() if since else None,
            "calling": self._engine.demand.calling_now(self.room_id),
        }