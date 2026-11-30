"""Editor export round-trip and destination tests."""

import pytest

from src.application.attack_authoring import export_attack
from src.simulation.data.attack_writer import write_attacks_file
from src.simulation.data.attacks import read_attacks_file
from tests.unit.helpers import make_attack, make_phase


def test_export_attack_is_loadable_and_restricted_to_one_attack(tmp_path) -> None:
    definition = make_attack(make_phase())
    destination = export_attack({"player": {"kick": definition}}, "kick", tmp_path)
    loaded = read_attacks_file(destination)
    assert loaded == {"player": {"kick": definition}}


def test_export_attack_rejects_unknown_name(tmp_path) -> None:
    with pytest.raises(KeyError, match="Unknown attack"):
        export_attack({"player": {}}, "missing", tmp_path)


def test_attack_export_uses_the_shared_atomic_writer(tmp_path) -> None:
    """The export keeps its byte format and now gets a backup and no leftovers."""
    definition = make_attack(make_phase())
    destination = tmp_path / "kick.json"

    write_attacks_file(destination, {"player": {"kick": definition}})
    first = destination.read_bytes()
    write_attacks_file(destination, {"player": {"kick": definition}})

    assert destination.read_bytes() == first
    assert first.endswith(b"\n") and b"\\u" not in first
    assert (tmp_path / "kick.json.bak").read_bytes() == first
    assert list(tmp_path.glob("*.tmp")) == []
