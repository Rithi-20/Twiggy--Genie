import React from "react";

const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

export default function OrderStatus({ order, onRefresh, embedded = false }) {
  if (!order) {
    return (
      <section className={embedded ? "embedded-panel" : "panel"}>
        <div className="panel-header">
          <h3>Order Tracking</h3>
        </div>
        <p className="muted empty-state">No active order yet.</p>
      </section>
    );
  }

  const orderId = order.id || order.order_id;
  const status = order.status || "PLACED";
  const currentIdx = STAGES.indexOf(status);

  return (
    <section className={embedded ? "embedded-panel" : "panel"}>
      <div className="panel-header">
        <h3>Order Tracking</h3>
        {onRefresh && (
          <button type="button" className="btn-link" onClick={() => onRefresh(orderId)}>
            Refresh
          </button>
        )}
      </div>

      <div className="order-meta">
        <div>
          <div className="muted small">Order ID</div>
          <code className="order-id">{orderId}</code>
        </div>
        <span className={`trace-badge ${status === "CANCELLED" ? "badge-fail" : "badge-ok"}`}>
          {status}
        </span>
      </div>

      {status === "CANCELLED" ? (
        <p className="muted small">This order has been cancelled.</p>
      ) : (
        <div className="timeline">
          {STAGES.map((stage, idx) => (
            <div
              key={stage}
              className={`timeline-step ${idx <= currentIdx ? "done" : ""} ${idx === currentIdx ? "active" : ""}`}
            >
              <span className="timeline-dot" />
              <span className="timeline-label">{stage.replaceAll("_", " ")}</span>
            </div>
          ))}
        </div>
      )}

      <div className="order-footer muted small">
        <span>Total: ₹{order.total_amount ?? order.final_amount ?? 0}</span>
        {order.eta_minutes ? <span>ETA: {order.eta_minutes} min</span> : null}
      </div>
    </section>
  );
}

