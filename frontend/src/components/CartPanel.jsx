import React from "react";

export default function CartPanel({ cart, onRefresh, embedded = false }) {
  const items = cart?.items || [];
  const isEmpty = items.length === 0;

  return (
    <section className={embedded ? "embedded-panel" : "panel"}>
      <div className="panel-header">
        <h3>Live Cart</h3>
        <button type="button" className="btn-link" onClick={onRefresh}>
          Refresh
        </button>
      </div>

      {isEmpty ? (
        <p className="muted empty-state">Your cart is empty. Ask Genie to add a dish.</p>
      ) : (
        <div className="cart-body">
          <div className="cart-rest">
            <strong>{cart.restaurant_name || cart.restaurant_id}</strong>
            {cart.eta_minutes ? <span className="pill">{cart.eta_minutes} min ETA</span> : null}
          </div>
          <ul className="cart-list">
            {items.map((item) => (
              <li key={item.dish_id} className="cart-item">
                <div>
                  <div className="cart-item-name">
                    {item.quantity} × {item.name}
                  </div>
                  <div className="muted small">
                    ₹{item.unit_price} each · {item.veg_type}
                    {item.jain_friendly ? " · Jain" : ""}
                  </div>
                </div>
                <strong>₹{item.line_total ?? item.unit_price * item.quantity}</strong>
              </li>
            ))}
          </ul>
          <div className="cart-total-row">
            <span>Total</span>
            <strong>₹{cart.total ?? cart.subtotal ?? 0}</strong>
          </div>
          {cart.version ? <div className="muted small">Cart version: v{cart.version}</div> : null}
        </div>
      )}
    </section>
  );
}

