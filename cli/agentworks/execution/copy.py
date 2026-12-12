"""Private archive staging over the existing VM execution channel."""

from __future__ import annotations

import tarfile
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from agentworks.errors import AgentworksError, ExternalError
from agentworks.execution import cancellation, copy_program
from agentworks.execution.requests import FromFile, PythonProgram, ToFile
from agentworks.interrupts import termination_as_interrupt

if TYPE_CHECKING:
    from agentworks.execution.access import VMAccess
    from agentworks.scp import CopyOperands


def copy_paths(access: VMAccess, operands: CopyOperands, *, recursive: bool, cwd: str | None) -> int:
    """Copy with bounded memory and transfer-sized private local disk staging."""
    cancellation.checkpoint()
    source = Path(copy_program.__file__).read_text(encoding="utf-8")
    try:
        with termination_as_interrupt(), tempfile.TemporaryDirectory(prefix="agw-scp-") as temporary:
            archive = Path(temporary) / "copy.tar.gz"
            args = ("receive" if operands.upload else "pack", operands.remote, "1" if recursive else "0")
            if operands.upload:
                with archive.open("wb") as output:
                    copy_program.pack(operands.local, output, recursive)
                access.run(PythonProgram(source, args, cwd=cwd, stdin=FromFile(archive), log_streams=False), check=True)
            else:
                access.run(PythonProgram(source, args, cwd=cwd, log_streams=False), stdout=ToFile(archive), check=True)
                cancellation.checkpoint()
                with archive.open("rb") as content:
                    copy_program.receive(operands.local, content, recursive)
    except AgentworksError as error:
        error.add_hint("The destination may contain partial changes.")
        raise
    except copy_program.CopyError as error:
        raise ExternalError(f"copy failed ({error}); destination may contain partial changes") from None
    except (OSError, ValueError, EOFError, tarfile.TarError) as error:
        detail = f"errno {error.errno}" if isinstance(error, OSError) else type(error).__name__
        raise ExternalError(f"copy failed ({detail}); destination may contain partial changes") from None
    return 0
