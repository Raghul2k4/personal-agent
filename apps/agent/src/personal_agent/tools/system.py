"""Read-only system status tool with user-controlled metric toggles."""

from __future__ import annotations

import os

import psutil

from personal_agent.security.monitoring import METRICS

from .base import CancelCheck, OutputSink, Tool, ToolDefinition, ToolResult


def _requested(args: dict[str, object]) -> list[str]:
    from personal_agent.runtime import monitoring

    raw = args.get("metrics")
    if isinstance(raw, list) and raw:
        return [str(item) for item in raw]
    return [metric for metric in METRICS if monitoring.enabled(metric)]


class SystemStatusTool(Tool):
    definition = ToolDefinition(
        name="system_status",
        description="Read current CPU, memory, disk, battery, or network status.",
        parameters={
            "type": "object",
            "properties": {
                "metrics": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(METRICS)},
                    "description": "Metrics to collect; omit for enabled defaults.",
                }
            },
            "additionalProperties": False,
        },
        action_class="read",
    )

    def scope_allowed(self, args: dict[str, object]) -> bool:
        from personal_agent.runtime import monitoring

        metrics = _requested(args)
        return bool(metrics) and all(
            metric in METRICS and monitoring.enabled(metric) for metric in metrics
        )

    async def execute(
        self,
        args: dict[str, object],
        on_output: OutputSink | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> ToolResult:
        lines: list[str] = []
        for metric in _requested(args):
            if should_cancel is not None and should_cancel():
                return ToolResult(False, "collection cancelled")
            if metric == "cpu":
                lines.append(f"CPU: {psutil.cpu_percent(interval=0.2):.1f}%")
            elif metric == "memory":
                memory = psutil.virtual_memory()
                lines.append(
                    f"Memory: {memory.percent:.1f}% used, "
                    f"{memory.used // (1024**2)} MB / {memory.total // (1024**2)} MB"
                )
            elif metric == "disk":
                disk = psutil.disk_usage(os.getcwd())
                lines.append(
                    f"Disk: {disk.percent:.1f}% used, "
                    f"{disk.used // (1024**3)} GB / {disk.total // (1024**3)} GB"
                )
            elif metric == "battery":
                battery = psutil.sensors_battery()
                lines.append(
                    f"Battery: {battery.percent:.1f}%" if battery else "Battery: unavailable"
                )
            elif metric == "network":
                counters = psutil.net_io_counters()
                lines.append(
                    f"Network: {counters.bytes_sent // 1024} KB sent, "
                    f"{counters.bytes_recv // 1024} KB received"
                )
            if on_output is not None:
                on_output(lines[-1] + "\n")
        return ToolResult(True, "\n".join(lines))
