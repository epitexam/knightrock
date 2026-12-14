from collections.abc import Sequence

from src.shared.debug_records import TickRecord


def inspect_rows(record: TickRecord, page: str) -> list[str]:
    rows = [f"# T{record.tick} · frame {record.frame} · {record.state}"]
    if record.hit_stop:
        rows.append("Hit stop")
    rows.extend("! " + event for event in record.events)
    if page == "Fight":
        _fight(rows, record)
    elif page == "Body":
        rows.extend(record.physics)
    elif page == "AI":
        rows.extend(record.ai or ("No AI on this actor",))
    elif page == "Nav":
        rows.extend(record.navigation or ("No navigator",))
        if record.attempts:
            rows.append("# Projection · velocity / step / outcome")
        for t in record.attempts:
            rows.append(f"{t.vx:+.0f}   {t.steps}   {t.result}")
            if t.result == "accepted":
                rows.append(f"Expected {t.path[-1][0]:.1f}, {t.path[-1][1]:.1f}")
    return rows


def timeline_rows(records: Sequence[TickRecord], record: TickRecord, dropped: int) -> list[str]:
    rows = [
        f"# Sequence {record.sequence} · {len(records)}/300",
        f"T{records[0].tick} ... T{records[-1].tick}   discarded {dropped}",
        f"Cursor  T{record.tick}   {record.state}",
        f"Feet   {record.position[0]:.1f} , {record.position[1]:.1f}",
    ]
    for r in reversed(records):
        if r.tick <= record.tick:
            rows.extend(f"T{r.tick}   {event}" for event in r.events)
    return rows


def _fight(rows: list[str], record: TickRecord) -> None:
    rows.extend(record.combat)
    if not record.pairs:
        rows.append("No tested pair in filter")
    for pair in record.pairs:
        rows.extend(
            [
                f"# {pair.kind}  {pair.source} > {pair.target}",
                f"{pair.outcome} · HP {pair.delta_hp:+g}",
                f"Zone {pair.zone if pair.zone is not None else '-'}   Sweeps {len(pair.swept)}",
            ]
        )
