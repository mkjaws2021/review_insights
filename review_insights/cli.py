"""Command-line interface."""

import sys
from pathlib import Path
from typing import Annotated

import typer

from review_insights.config import CONFIG_FILE_NAME, home_directory, load_config
from review_insights.errors import ReviewInsightsError

# Exit code for a problem the user can fix, the same one Typer uses for a bad argument
USAGE_ERROR = 2

app = typer.Typer(
    name="review-insights",
    help="Turn past review feedback into lessons and a checklist.",
    no_args_is_help=True,
)
config_app = typer.Typer(help="Work with the configuration file.", no_args_is_help=True)
app.add_typer(config_app, name="config")


@config_app.command("check")
def check_config(
    config: Annotated[
        str | None,
        typer.Option(help="File to check, instead of config.toml in the home directory."),
    ] = None,
) -> None:
    """Validate the configuration file and list its repositories."""
    path = Path(config) if config is not None else home_directory() / CONFIG_FILE_NAME
    loaded = load_config(path)
    typer.echo(f"{path} is valid")
    for name, repository in loaded.repositories.items():
        typer.echo(f"  {name}: {repository.project} on {repository.provider}")


def main() -> None:
    """Run the command line, reporting a known failure as one line instead of a traceback."""
    try:
        app()
    except ReviewInsightsError as error:
        typer.echo(f"Error: {error}", err=True)
        sys.exit(USAGE_ERROR)
