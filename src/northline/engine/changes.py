"""What changed between two snapshots (US7, FR-021, data-model ChangeReport, D39).

For every hub, each measure's history figure (value and status) and the hub's position in the
winter and all-hazards rankings are computed on both snapshots with the current configuration,
and only the differences are listed. The previous snapshot is the one published just before the
compared one; with a single snapshot there is nothing to compare and `NoEarlierSnapshot` says so.
Damage is not compared (D15: it is never part of a ranking or figure).
"""

from __future__ import annotations

import threading
from pathlib import Path

from pydantic import BaseModel

from northline.config import Config
from northline.engine.measures import Figure, UnknownHub, figure
from northline.engine.ranking import rank
from northline.snapshot import Snapshot, list_snapshots, open_snapshot

GROUPS = ("winter", "all")
NO_EARLIER = "There is no earlier snapshot to compare against: {snapshot_id} (data as of {data_as_of}) is the first one."


class NoEarlierSnapshot(LookupError):
    pass


class UnknownSnapshot(KeyError):
    def __init__(self, message: str, valid: list[str]):
        super().__init__(message)
        self.valid = valid


class SnapshotRef(BaseModel):
    snapshot_id: str
    data_as_of: str
    config_version: str  # the config the snapshot was built with


class FigureValue(BaseModel):
    value: float | None
    status: str


class FigureChange(BaseModel):
    measure_id: str
    label: str
    unit: str
    window: str  # the history window in words, the same for both snapshots
    old: FigureValue
    new: FigureValue


class RankChangeItem(BaseModel):
    ranking: str  # "winter" or "all"
    old_rank: int | None  # None: not ranked
    new_rank: int | None


class HubChange(BaseModel):
    hub_id: str
    hub_name: str
    figures: list[FigureChange]
    ranks: list[RankChangeItem]


class ChangeQuery(BaseModel):
    kind: str = "changes"
    hub_id: str | None
    from_snapshot: str
    to_snapshot: str


class ChangeReport(BaseModel):
    query: ChangeQuery
    from_snapshot: SnapshotRef
    to_snapshot: SnapshotRef
    hubs: list[HubChange]  # only hubs with a change, in config order
    unchanged_hubs: list[str]
    rankings_compared: list[str]
    window: str = "history"  # each figure change gives the window in words
    note: str
    config_version: str


_open_lock = threading.Lock()
_opened: dict[Path, Snapshot] = {}


def open_cached(path: Path) -> Snapshot:
    """Snapshots never change once published, so one open copy per folder serves every report
    (and keeps the engine caches, which key on the Snapshot object, from growing)."""
    key = path.resolve()
    with _open_lock:
        if key not in _opened:
            _opened[key] = open_snapshot(key)
        return _opened[key]


def resolve(root: Path, to_id: str, from_id: str | None) -> tuple[str, str]:
    """The pair to compare: `from_id` defaults to the snapshot published just before `to_id`."""
    ids = list_snapshots(root)
    for sid in (to_id, from_id):
        if sid is not None and sid not in ids:
            raise UnknownSnapshot(f"unknown snapshot {sid!r}", ids)
    if from_id is None:
        earlier = [s for s in ids if s < to_id]
        if not earlier:
            snap = open_cached(root / to_id)
            raise NoEarlierSnapshot(NO_EARLIER.format(snapshot_id=to_id, data_as_of=snap.data_as_of))
        from_id = earlier[-1]
    return from_id, to_id


def _ref(s: Snapshot) -> SnapshotRef:
    return SnapshotRef(snapshot_id=s.snapshot_id, data_as_of=s.data_as_of, config_version=s.manifest.get("config_version", ""))


def _value(f: Figure) -> FigureValue:
    return FigureValue(value=f.value, status=f.status)


def _positions(cfg: Config, snap: Snapshot, group: str) -> dict[str, int | None]:
    r = rank(cfg, snap, group)
    out: dict[str, int | None] = {row.hub_id: row.rank for row in r.rows}
    out.update({nr.hub_id: None for nr in r.not_ranked})
    return out


def compare_snapshots(cfg: Config, old: Snapshot, new: Snapshot, hub_id: str | None = None) -> ChangeReport:
    if hub_id is not None and hub_id not in {h.id for h in cfg.hubs}:
        raise UnknownHub(f"unknown hub {hub_id!r}", [hub_id])
    hubs = [h for h in cfg.hubs if hub_id is None or h.id == hub_id]
    before = {g: _positions(cfg, old, g) for g in GROUPS}
    after = {g: _positions(cfg, new, g) for g in GROUPS}
    changed: list[HubChange] = []
    unchanged: list[str] = []
    for hub in hubs:
        figs: list[FigureChange] = []
        for m in cfg.measures:
            f_old = figure(cfg, old, hub.id, m.id)
            f_new = figure(cfg, new, hub.id, m.id)
            if (f_old.value, f_old.status) != (f_new.value, f_new.status):
                figs.append(
                    FigureChange(
                        measure_id=m.id, label=m.label, unit=m.unit, window=f_new.period.description,
                        old=_value(f_old), new=_value(f_new),
                    )
                )
        ranks = [
            RankChangeItem(ranking=g, old_rank=before[g].get(hub.id), new_rank=after[g].get(hub.id))
            for g in GROUPS
            if before[g].get(hub.id) != after[g].get(hub.id)
        ]
        if figs or ranks:
            changed.append(HubChange(hub_id=hub.id, hub_name=hub.name, figures=figs, ranks=ranks))
        else:
            unchanged.append(hub.id)
    old_ref, new_ref = _ref(old), _ref(new)
    note = (
        "Both snapshots are computed with the current configuration over the history window, so only "
        "the data differs."
    )
    if old_ref.config_version != new_ref.config_version:
        note += (
            f" The earlier snapshot was built with configuration {old_ref.config_version} and the later one "
            f"with {new_ref.config_version}; data the earlier configuration did not load shows as a change."
        )
    return ChangeReport(
        query=ChangeQuery(hub_id=hub_id, from_snapshot=old.snapshot_id, to_snapshot=new.snapshot_id),
        from_snapshot=old_ref,
        to_snapshot=new_ref,
        hubs=changed,
        unchanged_hubs=unchanged,
        rankings_compared=list(GROUPS),
        note=note,
        config_version=cfg.version,
    )


def changes(cfg: Config, root: str | Path, to_id: str, from_id: str | None = None, hub_id: str | None = None) -> ChangeReport:
    """The change report between `from_id` (default: the previous snapshot) and `to_id`."""
    root = Path(root)
    if hub_id is not None and hub_id not in {h.id for h in cfg.hubs}:
        raise UnknownHub(f"unknown hub {hub_id!r}", [hub_id])  # before the snapshot check, so the hub error wins
    from_id, to_id = resolve(root, to_id, from_id)
    return compare_snapshots(cfg, open_cached(root / from_id), open_cached(root / to_id), hub_id)
