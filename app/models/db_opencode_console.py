from sqlmodel import Field, SQLModel


class OpenCodeConsoleState(SQLModel, table=True):  # type: ignore[call-arg]
    """Per-account progress and outcome of the OpenCode console usage-event collector."""

    __tablename__ = "opencode_console_state"
    account_id: str = Field(primary_key=True)
    # ``startedAt`` (epoch ms) of the newest request an earlier cycle ingested; the next cycle
    # reads back to here, so a request still in flight is never skipped.
    high_water_ms: int = 0
    # Start (epoch ms) of the window the console log has covered since the first good cycle. The
    # sidecar's own events from before it are not in the console and stay.
    covered_since_ms: int = 0
    # A stretch (epoch ms) inside that window the console did not read: the sidecar kept its
    # events while the account was failing or the server was down. 0 means none.
    hole_start_ms: int = 0
    hole_end_ms: int = 0
    # Set by the Data Health fixer ``opencode_console_overlap`` (or a first read the page cap cut
    # short): following good cycles read the log below ``covered_since_ms`` back to here, one
    # capped step each, replacing the sidecar's Go-tier events they cover with the console's copy.
    # Cleared once reached. 0 means none.
    backfill_from_ms: int = 0
    cycles: int = 0
    last_cycle_at: float = 0
    last_outcome: str = "never_run"
    last_events: int = 0
    # Cycles in a row that failed; 0 after a successful one.
    consecutive_failures: int = 0
