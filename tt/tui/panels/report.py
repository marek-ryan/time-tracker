from __future__ import annotations

from textual.widgets import Static

from tt import db
from tt.display import fmt_duration

BAR_MAX = 24
BAR_CHAR = "█"


class ReportPanel(Static, can_focus=True):
    BORDER_TITLE = "[4] Report"

    def __init__(self, **kwargs) -> None:
        super().__init__("[dim]Loading…[/dim]", markup=True, **kwargs)
        self._project_filter: str | None = None

    def on_mount(self) -> None:
        self.refresh_data()
        self.set_interval(30, self.refresh_data)

    def set_filter(self, project: str | None) -> None:
        self._project_filter = project
        self.refresh_data()

    def refresh_data(self) -> None:
        weeks = db.get_weekly_totals(weeks=8, project=self._project_filter)
        stats = db.get_project_stats()

        if not weeks:
            self.update("[dim]No data[/dim]")
            return

        max_sec = max((w["total_sec"] for w in weeks), default=0)

        lines = []

        # Filter label
        if self._project_filter:
            lines.append(f"[yellow]Filter: {self._project_filter}[/yellow]\n")

        # Weekly bars
        for w in weeks:
            label = f"{w['label']:<12}"
            total = w["total_sec"]
            dur = fmt_duration(total) if total > 0 else "—"
            bar_width = max(1, round((total / max_sec) * BAR_MAX)) if max_sec > 0 else 0
            bar = BAR_CHAR * bar_width if bar_width else ""
            lines.append(f"[dim]{label}[/dim]  [bold]{dur:<9}[/bold]  [cyan]{bar}[/cyan]")

        # Totals
        total_30d = sum(w["total_sec"] for w in weeks[:5])  # ~30 days
        weeks_with_data = sum(1 for w in weeks if w["total_sec"] > 0)
        avg = total_30d / max(weeks_with_data, 1)

        lines.append("")
        lines.append(f"[dim]30-day total:  [/dim][bold]{fmt_duration(total_30d)}[/bold]")
        lines.append(f"[dim]Avg / week:    [/dim][bold]{fmt_duration(avg)}[/bold]")

        # Project breakdown (top 5)
        if stats and not self._project_filter:
            lines.append("")
            lines.append("[dim]─ Projects ─────────────[/dim]")
            from tt.config import get_project_color, load_colors
            colors = load_colors()
            max_proj = max((p["total_sec"] for p in stats[:5]), default=0)
            for p in stats[:5]:
                color = get_project_color(p["project"], colors)
                bar_w = max(1, round((p["total_sec"] / max_proj) * 12)) if max_proj > 0 else 0
                bar = BAR_CHAR * bar_w
                lines.append(
                    f"[{color}]{p['project']:<12}[/{color}]  "
                    f"[dim]{fmt_duration(p['total_sec']):<8}[/dim]  "
                    f"[{color}]{bar}[/{color}]"
                )

        self.update("\n".join(lines))
