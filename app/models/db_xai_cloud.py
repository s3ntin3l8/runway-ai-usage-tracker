from sqlmodel import Field, SQLModel


class XaiCloudState(SQLModel, table=True):  # type: ignore[call-arg]
    """Per-account progress and outcome of the Grok cloud usage-event collector."""

    __tablename__ = "xai_cloud_state"
    account_id: str = Field(primary_key=True)
    # Epoch ms up to which the dashboard has been read; the next cycle reads back a short overlap.
    high_water_ms: int = 0
    # Start (epoch ms) of the window the cloud ledger has covered since the first good cycle.
    # Earlier sidecar events stay as the sidecar stored them.
    covered_since_ms: int = 0
    # Stretches inside that window the cloud ledger did not read (the sidecar kept its events while
    # the account was failing or the server was down): JSON list of [start_ms, end_ms], end_ms 0
    # while not yet recovered. Read with `coverage.holes_of`.
    holes_json: str | None = None
    # Set when a first read (or a previous backfill step) was cut short by the page cap: following
    # good cycles read below `covered_since_ms` back to here, one capped step each. 0 means none.
    backfill_from_ms: int = 0
    # Cloud-owned stretches inside the covered window an ongoing cycle cut short by the page cap
    # did not read: JSON list of [start_ms, end_ms]. The sidecar's copies there were already
    # superseded at ingest, so later cycles read them and replace any rows still present. Read
    # with `xai_cloud_events.pending_gaps_of`.
    pending_gaps_json: str | None = None
    cycles: int = 0
    last_cycle_at: float = 0
    last_outcome: str = "never_run"
    last_events: int = 0
    # Cycles in a row that failed; 0 after a successful one.
    consecutive_failures: int = 0
