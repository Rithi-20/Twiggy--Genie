import React, { useEffect, useState } from "react";
import { api } from "../services/api.js";

export default function GroupJoinPage({ code }) {
  const [group, setGroup] = useState(null);
  const [memberName, setMemberName] = useState(() => localStorage.getItem("twiggy_friend_name") || "");
  const [error, setError] = useState("");
  const [addedMsg, setAddedMsg] = useState("");
  const [loading, setLoading] = useState(true);
  const [addingId, setAddingId] = useState("");

  useEffect(() => {
    let active = true;
    const load = (initial = false) => {
      api
        .getGroup(code)
        .then((data) => {
          if (!active) return;
          setGroup(data);
          setError("");
        })
        .catch((err) => {
          if (active) setError(err.message || "Group order not found.");
        })
        .finally(() => {
          if (active && initial) setLoading(false);
        });
    };
    load(true);
    const timer = setInterval(() => load(false), 4000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [code]);

  const handleAdd = async (dish) => {
    const cleanName = memberName.trim();
    if (!cleanName) {
      setError("Please enter your name first.");
      return;
    }
    localStorage.setItem("twiggy_friend_name", cleanName);
    setError("");
    setAddedMsg("");
    setAddingId(dish.dish_id);
    try {
      const updated = await api.addGroupItem(code, {
        member_name: cleanName,
        dish_id: dish.dish_id,
        quantity: 1,
      });
      setGroup((prev) => ({ ...updated, menu: prev?.menu || [] }));
      setAddedMsg(`Added ${dish.name} for ${cleanName}!`);
      setTimeout(() => setAddedMsg(""), 2200);
    } catch (err) {
      setError(err.message || "Could not add dish.");
    } finally {
      setAddingId("");
    }
  };

  if (loading) {
    return <div className="loading-screen">Loading group order {code}...</div>;
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-inline">
          <span className="brand-badge">TG</span>
          <div>
            <strong>Twiggy Group Order</strong>
            <div className="muted small">
              {group ? `${group.restaurant_name} · ${group.restaurant_city}` : code}
            </div>
          </div>
        </div>
        <a href="/" className="btn-secondary" style={{ textDecoration: "none" }}>
          Open Genie
        </a>
      </header>

      <main className="group-join-grid">
        <section className="panel">
          <div className="panel-header">
            <h2>Menu</h2>
            {group && (
              <span className={`pill ${group.status === "OPEN" ? "pill-ok" : "pill-warn"}`}>
                {group.status}
              </span>
            )}
          </div>

          <label className="group-label" style={{ marginBottom: 12 }}>
            Your Name
            <input
              value={memberName}
              onChange={(e) => setMemberName(e.target.value)}
              placeholder="e.g. Rahul"
            />
          </label>

          {error && <div className="error-banner">{error}</div>}
          {addedMsg && <div className="success-banner">{addedMsg}</div>}

          <ul className="cart-list">
            {(group?.menu || []).map((dish) => (
              <li key={dish.dish_id} className="cart-item" style={{ alignItems: "center" }}>
                <div>
                  <div className="cart-item-name">{dish.name}</div>
                  <div className="muted small">
                    ₹{dish.price} · {dish.veg_type}
                    {dish.jain_friendly ? " · Jain" : ""} · Spice {dish.spice_level}/5
                    {dish.allergens?.length ? ` · Contains: ${dish.allergens.join(", ")}` : ""}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn-primary"
                  style={{ padding: "6px 12px", fontSize: "0.84rem" }}
                  disabled={group?.status !== "OPEN" || addingId === dish.dish_id}
                  onClick={() => handleAdd(dish)}
                >
                  {addingId === dish.dish_id ? "..." : "+ Add"}
                </button>
              </li>
            ))}
          </ul>
        </section>

        <aside className="panel">
          <div className="panel-header">
            <h3>Shared Cart</h3>
            <span className="pill">{group?.item_count || 0} item(s)</span>
          </div>

          {(group?.items || []).length === 0 ? (
            <p className="muted small">No dishes added yet. Be the first!</p>
          ) : (
            <ul className="cart-list">
              {group.items.map((item) => (
                <li key={item.id} className="cart-item">
                  <div>
                    <div className="cart-item-name">
                      {item.quantity} × {item.dish_name}
                    </div>
                    <div className="muted small">{item.member_name}</div>
                  </div>
                  <strong>₹{item.line_total}</strong>
                </li>
              ))}
            </ul>
          )}

          <div className="cart-total-row">
            <span>Total</span>
            <strong>₹{group?.total || 0}</strong>
          </div>
          <p className="muted small" style={{ marginTop: 10 }}>
            Once everyone adds their dishes, the host clicks <strong>Move to My Cart</strong> in Genie to place one combined order.
          </p>
        </aside>
      </main>
    </div>
  );
}
