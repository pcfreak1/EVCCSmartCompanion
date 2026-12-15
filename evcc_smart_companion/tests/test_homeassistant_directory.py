import pytest

from companion.homeassistant_directory import mobile_links


@pytest.mark.parametrize("ambiguous", [None, "owner", "device", "platform", "service"])
def test_mobile_links_require_verified_device_and_unique_owner(ambiguous):
    persons = {
        "storage": [{"user_id": "alice", "device_trackers": ["device_tracker.alice"]}],
        "config": [],
    }
    devices = [{"id": "phone", "name": "Téléphone Алиса", "name_by_user": "Slaapkamer"}]
    entities = [
        {"entity_id": "device_tracker.alice", "device_id": "phone", "platform": "mobile_app"},
        {"entity_id": "notify.phone", "device_id": "phone", "platform": "mobile_app"},
    ]
    target = "notify.mobile_app_telephone_alisa"
    targets = [target, "notify.mobile_app_slaapkamer", "notify.mobile_app_shared_tablet"]
    if ambiguous == "owner":
        persons["config"].append({"user_id": "bob", "device_trackers": ["device_tracker.alice"]})
    elif ambiguous == "device":
        devices.append({"id": "second", "name": "Telephone Alisa"})
        entities.append({"entity_id": "notify.second", "device_id": "second", "platform": "mobile_app"})
    elif ambiguous == "platform":
        entities[0]["platform"] = "router"
    elif ambiguous == "service":
        targets.remove(target)

    assert mobile_links(persons, entities, devices, targets) == ({} if ambiguous else {"alice": [target]})
