import React, { useState } from "react";

function TraceItem({ entry }) {
  const [open, setOpen] = useState(false);
  const statusClass =
    entry.status === "running" ? "badge-running" : entry.success ? "badge-ok" : "badge-fail";
  const statusLabel = entry.status === "running" ? "running" : entry.success ? "completed" : "blocked";

  return (
    <li className="trace-item">
      <button type="button" className="trace-head" onClick={() => setOpen((v) => !v)}>
        <span className="trace-name">{entry.tool}</span>
        <span className={`trace-badge ${statusClass}`}>{statusLabel}</span>
        {typeof entry.duration_ms === "number" && (
          <span className="muted small">{entry.duration_ms}ms</span>
        )}
      </button>
      {entry.summary && <div className="trace-summary">{entry.summary}</div>}
      {open && entry.arguments && (
        <pre className="trace-details">{JSON.stringify(entry.arguments, null, 2)}</pre>
      )}
    </li>
  );
}

export default function ToolTrace({ trace, embedded = false }) {
  return (
    <section className={embedded ? "embedded-panel" : "panel"}>
      <div className="panel-header">
        <h3>MCP Tool Trace</h3>
        <span className="muted small">{trace.length} call(s)</span>
      </div>

      {trace.length === 0 ? (
        <p className="muted empty-state">Live MCP tool calls will appear here as Genie works.</p>
      ) : (
        <ul className="trace-list">
          {trace.map((entry, idx) => (
            <TraceItem key={entry.id || idx} entry={entry} />
          ))}
        </ul>
      )}
    </section>
  );
}

