
from core.planner import AraniPlanner
from rich.console import Console
from rich.panel import Panel

console = Console()


def main():
    console.print(
        Panel("ARANI — TASK PLANNER TEST", style="bold cyan")
    )

    planner = AraniPlanner()

    task = (
        "Create a Python calculator with addition, subtraction, "
        "multiplication, division, and pytest unit tests. "
        "Handle division by zero."
    )

    console.print("[bold yellow]Task:[/bold yellow]")
    console.print(task)

    console.print("\n[bold cyan]Arani is planning...[/bold cyan]\n")

    plan = planner.create_plan(task)

    console.print(
        Panel(
            f"[bold]{plan.task_title}[/bold]\n\n{plan.goal}",
            title="Arani Plan",
            border_style="green",
        )
    )

    for step in plan.steps:
        console.print(
            f"[bold cyan]{step.step_number}.[/bold cyan] "
            f"{step.description}"
        )
        console.print(f"   [dim]Action: {step.action}[/dim]")

    if plan.risks:
        console.print("\n[bold red]Risks & Considerations[/bold red]")
        for risk in plan.risks:
            console.print(f" • {risk}")

    console.print("\n[bold green]Planning completed successfully.[/bold green]")


if __name__ == "__main__":
    main()
