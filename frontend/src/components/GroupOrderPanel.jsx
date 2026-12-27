import React, { useEffect, useState } from "react";
import { api } from "../services/api.js";

export default function GroupOrderPanel({ token, userCity, onMergedToCart, embedded = false }) {
  const storageKey = `twiggy_active_group_${userCity || "default"}`;
  const [groupCode, setGroupCode] = useState(() => localStorage.getItem(storageKey) || "");
  const [group, setGroup] = useState(null);
  const [restaurants, setRestaurants] = useState([]);
  const [selectedRestId, setSelectedRestId] = useState("");
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  // Load open restaurants in host's city when no active group is open.
  useEffect(() => {
    if (!token || groupCode) return;
    let active = true;
    api
      .listRestaurants(token, userCity)
      .then((res) => {
        if (!active) return;
        const list = res.results || [];
        setRestaurants(list);
        if (list.length > 0 && !selectedRestId) setSelectedRestId(list[0].id);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [token, userCity, groupCode, selectedRestId]);

  // Poll active group order every 4s so friends' additions appear live.
  useEffect(() => {
    if (!groupCode) return undefined;
    let active = true;
    const fetchGroup = () => {
      api
        .getGroup(groupCode)
        .then((data) => {
          if (active) setGroup(data);
        })
        .catch(() => {
          if (active) {
            localStorage.removeItem(storageKey);
            setGroupCode("");
            setGroup(null);
          }
        });
    };
    fetchGroup();
    const timer = setInterval(fetchGroup, 4000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [groupCode, storageKey]);

  const handleStart = async () => {
    if (!selectedRestId) return;
    setError("");
    setLoading(true);
    try {
      const created = await api.createGroup(token, selectedRestId);
      setGroup(created);
      setGroupCode(created.code);
      localStorage.setItem(storageKey, created.code);
    } catch (err) {
      setError(err.message || "Could not start group order.");
    } finally {
      setLoading(false);
    }
  };

  const shareUrl = groupCode ? `${window.location.origin}/?group=${groupCode}` : "";

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("Copy failed — select and copy the link manually.");
    }
  };

  const handleCheckout = async () => {
    if (!groupCode) return;
    setError("");
    setLoading(true);
    try {
      const cartData = await api.checkoutGroup(token, groupCode);
      localStorage.removeItem(storageKey);
      setGroupCode("");
      setGroup(null);
      onMergedToCart?.(cartData);
    } catch (err) {
      setError(err.message || "Could not move group items to your cart.");
    } finally {
      setLoading(false);
    }
  };

  const handleEndSession = () => {
    localStorage.removeItem(storageKey);
    setGroupCode("");
    setGroup(null);
    setError("");
  };

  return (
    <section className={embedded ? "embedded-panel" : "panel"}>
      <div className="panel-header">
        <h3>Group Order</h3>
        {groupCode && (
          <button type="button" className="btn-link" onClick={handleEndSession}>
            New
          </button>
        )}
      </div>

      {!groupCode ? (
        <div className="group-setup">
          <p className="muted small">
            Pick a restaurant and share a link so friends can add their dishes to one cart — no login needed for them.
          </p>
          <label className="group-label">
            Restaurant
            <select value={selectedRestId} onChange={(e) => setSelectedRestId(e.target.value)}>
              {restaurants.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} · {r.cuisine}
                </option>
              ))}
            </select>
          </label>
          {error && <div className="error-banner">{error}</div>}
          <button type="button" className="btn-primary" onClick={handleStart} disabled={loading || !selectedRestId}>
            {loading ? "Creating..." : "Start Group Order"}
          </button>
        </div>
      ) : (
        <div className="group-active">
          <div className="cart-rest">
            <strong>{group?.restaurant_name || "Loading..."}</strong>
            <span className="pill pill-ok">{group?.code || groupCode}</span>
          </div>

          <div className="share-box">
            <input type="text" readOnly value={shareUrl} onFocus={(e) => e.target.select()} />
            <button type="button" className="btn-secondary" onClick={handleCopy}>
              {copied ? "Copied!" : "Copy"}
            </button>
          </div>

          {(group?.items || []).length === 0 ? (
            <p className="muted small empty-state">Waiting for friends to add dishes via the link...</p>
          ) : (
            <ul className="cart-list">
              {group.items.map((item) => (
                <li key={item.id} className="cart-item">
                  <div>
                    <div className="cart-item-name">
                      {item.quantity} × {item.dish_name}
                    </div>
                    <div className="muted small">Added by {item.member_name}</div>
                  </div>
                  <strong>₹{item.line_total}</strong>
                </li>
              ))}
            </ul>
          )}

          <div className="cart-total-row">
            <span>Group Total</span>
            <strong>₹{group?.total || 0}</strong>
          </div>

          {error && <div className="error-banner">{error}</div>}

          <button
            type="button"
            className="btn-primary"
            style={{ width: "100%", marginTop: 10 }}
            onClick={handleCheckout}
            disabled={loading || !(group?.items || []).length || group?.status !== "OPEN"}
          >
            {loading ? "Moving to Cart..." : "Move to My Cart"}
          </button>
        </div>
      )}
    </section>
  );
}
