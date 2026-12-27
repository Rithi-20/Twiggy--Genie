import React, { useState } from "react";
import { api } from "../services/api.js";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"];
const DIETS = [
  { value: "veg", label: "Veg" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-veg" },
];

export default function AuthForm({ onAuthenticated }) {
  const [mode, setMode] = useState("login"); // login | signup
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [diet, setDiet] = useState("veg");
  const [allergensText, setAllergensText] = useState("");
  const [deliveryAddress, setDeliveryAddress] = useState("");

  const parseAllergens = () =>
    allergensText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSuccess("");
    setLoading(true);
    try {
      if (mode === "login") {
        const res = await api.login({ email, password });
        onAuthenticated(res.access_token, res.user);
      } else {
        await api.signup({
          name,
          email,
          password,
          city,
          delivery_address: deliveryAddress.trim() || null,
          dietary_preference: diet,
          allergens: parseAllergens(),
        });
        setPassword("");
        setMode("login");
        setSuccess("Account created successfully! Please log in to continue.");
      }
    } catch (err) {
      setError(err.message || "Authentication failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="brand-row">
          <span className="brand-badge">TG</span>
          <div>
            <h1>Twiggy Genie</h1>
          </div>
        </div>

        <div className="tab-row tab-row-2">
          <button
            type="button"
            className={mode === "login" ? "tab active" : "tab"}
            onClick={() => {
              setMode("login");
              setError("");
            }}
          >
            Login
          </button>
          <button
            type="button"
            className={mode === "signup" ? "tab active" : "tab"}
            onClick={() => {
              setMode("signup");
              setError("");
              setSuccess("");
            }}
          >
            Sign Up
          </button>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {mode === "signup" && (
            <label>
              Name
              <input value={name} onChange={(e) => setName(e.target.value)} required placeholder="Asha Rao" />
            </label>
          )}

          {(mode === "login" || mode === "signup") && (
            <>
              <label>
                Email
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  placeholder="you@example.com"
                />
              </label>
              <label>
                Password
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  minLength={mode === "signup" ? 8 : 1}
                  placeholder="••••••••"
                />
              </label>
            </>
          )}

          {mode === "signup" && (
            <div className="grid-2">
              <label>
                City
                <select value={city} onChange={(e) => setCity(e.target.value)}>
                  {CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Diet
                <select value={diet} onChange={(e) => setDiet(e.target.value)}>
                  {DIETS.map((d) => (
                    <option key={d.value} value={d.value}>
                      {d.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="grid-span-2">
                Allergens (optional, comma-separated)
                <input
                  value={allergensText}
                  onChange={(e) => setAllergensText(e.target.value)}
                  placeholder="e.g. peanut, dairy"
                />
              </label>
              {mode === "signup" && (
                <label className="grid-span-2">
                  Delivery Address
                  <input
                    value={deliveryAddress}
                    onChange={(e) => setDeliveryAddress(e.target.value)}
                    placeholder="e.g. 42 MG Road, Indiranagar, Bengaluru"
                  />
                </label>
              )}
            </div>
          )}

          {success && <div className="success-banner">{success}</div>}
          {error && <div className="error-banner">{error}</div>}

          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? "Please wait..." : mode === "login" ? "Login" : "Create Account"}
          </button>
        </form>

        <p className="auth-switch muted small">
          {mode === "login" ? (
            <>
              New user?{" "}
              <button
                type="button"
                className="btn-link"
                onClick={() => {
                  setMode("signup");
                  setError("");
                  setSuccess("");
                }}
              >
                Sign up
              </button>
            </>
          ) : (
            <>
              Already have an account?{" "}
              <button
                type="button"
                className="btn-link"
                onClick={() => {
                  setMode("login");
                  setError("");
                }}
              >
                Login
              </button>
            </>
          )}
        </p>
      </div>
    </div>
  );
}

