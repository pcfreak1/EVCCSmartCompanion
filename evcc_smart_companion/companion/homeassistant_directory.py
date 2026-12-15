from collections import defaultdict
from typing import Any

from slugify import slugify


def mobile_links(
    persons: dict[str, Any],
    entities: list[Any],
    devices: list[Any],
    targets: list[str],
) -> dict[str, list[str]]:
    """Resolve unambiguous HA person → mobile tracker → device → notify service links."""
    mobile_by_entity = {
        row["entity_id"]: row["device_id"]
        for row in entities
        if isinstance(row, dict)
        and row.get("platform") == "mobile_app"
        and isinstance(row.get("device_id"), str)
        and isinstance(row.get("entity_id"), str)
    }
    notify_devices = {device for entity, device in mobile_by_entity.items() if entity.startswith("notify.")}
    trackers = {
        entity: device
        for entity, device in mobile_by_entity.items()
        if entity.startswith("device_tracker.") and device in notify_devices
    }
    device_names: dict[str, str] = {}
    devices_by_target = defaultdict(set)
    known_devices = set(mobile_by_entity.values())
    available = set(targets)
    for row in devices:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in known_devices:
            continue
        name = row.get("name")
        if not isinstance(name, str):
            continue
        target = "notify." + slugify(f"mobile_app_{name}", separator="_")
        if target in available:
            device_names[row["id"]] = target
            devices_by_target[target].add(row["id"])

    owners = defaultdict(set)
    for source in ("storage", "config"):
        entries = persons.get(source)
        if not isinstance(entries, list):
            continue
        for person in entries:
            if not isinstance(person, dict) or not isinstance(person.get("user_id"), str):
                continue
            assigned = person.get("device_trackers")
            if not isinstance(assigned, list):
                continue
            for tracker in assigned:
                if not isinstance(tracker, str) or tracker not in trackers:
                    continue
                target = device_names.get(trackers[tracker])
                if target and len(devices_by_target[target]) == 1:
                    owners[target].add(person["user_id"])

    links = defaultdict(list)
    for target, user_ids in sorted(owners.items()):
        if len(user_ids) == 1:
            links[next(iter(user_ids))].append(target)
    return dict(links)
