"""Per-user scheduled task that relaunches the Windows tray sidecar.

The ``HKCU\\…\\Run`` value only starts the sidecar at logon. This task runs the
executable again every few minutes, so a process that died comes back; while it
is alive the single-instance lock turns the extra launch into a no-op
(``sidecar_app/relaunch.py``). No elevation: the task belongs to the signed-in
user and runs in their session.

``installer/windows/runway-sidecar.nsi`` deletes the task by the same name.
"""

import logging
import os
import pathlib
import subprocess
import tempfile
from xml.sax.saxutils import escape

logger = logging.getLogger(__name__)

# What marks a launch as the task's own; read by ``sidecar_app/__main__.py``.
RELAUNCH_ARG = "--relaunch"
TASK_NAME_PREFIX = "Runway Sidecar"
# Each launch unpacks the onefile build, so stay near the 10-minute promise.
_INTERVAL = "PT9M"
_TIMEOUT_S = 30
_CREATE_NO_WINDOW = 0x08000000

# The Task Scheduler defaults would skip the run on battery power and kill a
# sidecar the task had started after 72 hours; both are switched off here.
_TASK_XML = """\
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <TimeTrigger>
      <Enabled>true</Enabled>
      <StartBoundary>2020-01-01T00:00:00</StartBoundary>
      <Repetition>
        <Interval>{interval}</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{command}</Command>
      <Arguments>{arguments}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def task_name() -> str:
    """Task names are machine-wide, so each Windows user gets their own."""
    return f"{TASK_NAME_PREFIX} ({os.environ.get('USERNAME', '')})"


def task_xml(executable: str) -> str:
    domain = os.environ.get("USERDOMAIN", "")
    user = os.environ.get("USERNAME", "")
    return _TASK_XML.format(
        interval=_INTERVAL,
        user=escape(f"{domain}\\{user}" if domain else user),
        command=escape(executable),
        arguments=RELAUNCH_ARG,
    )


def _schtasks(*args: str, quiet: bool = False) -> bool:
    """Run ``schtasks.exe`` without a console window; a failure is only logged."""
    exe = pathlib.Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "schtasks.exe"
    try:
        result = subprocess.run(  # noqa: S603
            [str(exe), *args],
            capture_output=True,
            timeout=_TIMEOUT_S,
            check=False,
            creationflags=_CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except (OSError, subprocess.SubprocessError):
        logger.warning("Could not run schtasks %s", args[0], exc_info=True)
        return False
    if result.returncode != 0:
        if quiet:
            return False
        logger.warning(
            "schtasks %s failed (%d): %s",
            args[0],
            result.returncode,
            result.stderr.decode(errors="replace").strip(),
        )
        return False
    return True


def register(executable: str) -> bool:
    """Create or replace the relaunch task for *executable*."""
    try:
        with tempfile.TemporaryDirectory() as folder:
            definition = pathlib.Path(folder) / "task.xml"
            definition.write_text(task_xml(executable), encoding="utf-16")
            return _schtasks("/Create", "/TN", task_name(), "/XML", str(definition), "/F")
    except OSError:
        logger.warning("Could not write the relaunch task definition", exc_info=True)
        return False


def remove() -> None:
    """Delete the relaunch task if it exists."""
    if _schtasks("/Query", "/TN", task_name(), quiet=True):
        _schtasks("/Delete", "/TN", task_name(), "/F")
