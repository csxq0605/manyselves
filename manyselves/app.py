"""Main application entry point."""

from pathlib import Path
from typing import Annotated

import typer
from loguru import logger
from rich.console import Console

from .application.backend_api import BackendAPIImpl as BackendAPIImpl
from .application.runtime_host import RuntimeHost
from .branding import DESCRIPTOR_ZH, PRODUCT_NAME
from .utils import setup_exception_handler, setup_logging

console = Console()
app = typer.Typer(
    name="manyselves",
    help=f"{PRODUCT_NAME} — {DESCRIPTOR_ZH}",
    rich_markup_mode="rich",
    no_args_is_help=True,
)


class ManyselvesApp:
    """Main Manyselves application (non-GUI lifecycle wrapper)."""

    def __init__(self, runtime_host: RuntimeHost | None = None):
        """Initialize application."""
        self._runtime_host = runtime_host or RuntimeHost.create()
        self.config_manager = self._runtime_host.config_manager
        self.bus = self._runtime_host.bus
        self.backend = self._runtime_host.backend
        self.loop_manager = self._runtime_host.loop_manager

    async def startup(self, workspace: Path) -> bool:
        """Start the runtime. Returns True if successful.

        Args:
            workspace: Project workspace path.

        Returns:
            True if startup successful, False if no provider keys configured.
        """
        from .application.errors import RuntimeStartupError

        try:
            await self._runtime_host.start(workspace)
        except RuntimeStartupError as exc:
            if exc.code == "NO_PROVIDER_KEYS":
                return False
            raise

        self.loop_manager = self._runtime_host.loop_manager
        return True

    async def shutdown(self) -> None:
        """Shutdown application."""
        await self._runtime_host.stop()
        self.loop_manager = self._runtime_host.loop_manager
        logger.info("Application shut down")


def _try_sync_presets(silent: bool = False) -> bool:
    """Try to sync presets from cc-switch. Returns True on success."""
    from .core.preset_sync import is_cached, sync_presets

    try:
        if is_cached():
            logger.debug("Presets already cached, skipping auto-sync")
            return True
        n = sync_presets(timeout=10)
        logger.info("Auto-synced {} preset files from cc-switch", n)
        return True
    except Exception as e:
        if not silent:
            logger.warning("Preset sync failed (network/proxy issue): {}", e)
        return False


@app.command()
def main(
    sync_presets: Annotated[
        bool,
        typer.Option(
            "--sync-presets",
            help="从 cc-switch 仓库同步最新预设模板并退出",
        ),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option(
            "-v", "--verbose",
            help="输出 DEBUG 级别调试信息",
        ),
    ] = False,
    debug_agent: Annotated[
        list[str],
        typer.Option(
            "--debug-agent",
            help="在调试模式下启动指定的 Agent（可重复使用）",
        ),
    ] = [],  # noqa: B006
) -> None:
    """Manyselves — 由文档定义 Agent 团队的本地工作空间。

    启动 Web 服务器请运行: python run_web.py
    """
    # Handle --sync-presets (CLI mode)
    if sync_presets:
        setup_logging(log_level="INFO", log_to_file=True)
        console.print("[bold cyan]Syncing presets from cc-switch...[/bold cyan]")
        ok = _try_sync_presets(silent=False)
        if ok:
            from .config.presets import load_presets

            presets = load_presets()
            console.print(f"[green]Sync complete. {len(presets)} presets available.[/green]")
        else:
            console.print("[red]Sync failed. Check network/proxy settings.[/red]")
        raise typer.Exit(code=0 if ok else 1)

    log_level = "DEBUG" if verbose else "INFO"
    setup_logging(log_level=log_level, log_to_file=True)
    setup_exception_handler()

    logger.info("{} — use 'python run_web.py' to start the web server.", PRODUCT_NAME)
    console.print(
        f"[bold]{PRODUCT_NAME}[/bold] — 请运行 [cyan]python run_web.py[/cyan] 启动 Web 服务器。"
    )
    if debug_agent:
        console.print(f"[yellow]--debug-agent 仅在 Web 服务运行时生效。指定的 agent: {', '.join(debug_agent)}[/yellow]")


if __name__ == "__main__":
    app()
