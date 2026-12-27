-- Optional SQL schema reference for Supabase SQL Editor.
-- You normally do NOT need to run this manually because `python scripts/seed.py`
-- calls `init_db()` (SQLAlchemy Base.metadata.create_all) automatically.
--
-- If you want to create the tables via Supabase SQL Editor first, run this script,
-- then run `python scripts/seed.py` from `backend/` to load all 120 restaurants and 3,000 dishes.

CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(36) PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    hashed_password TEXT NOT NULL,
    city VARCHAR(64) NOT NULL DEFAULT 'Bengaluru',
    delivery_address VARCHAR(500),
    delivery_lat DOUBLE PRECISION,
    delivery_lng DOUBLE PRECISION,
    dietary_preference VARCHAR(32) NOT NULL DEFAULT 'veg',
    allergens JSONB NOT NULL DEFAULT '[]'::jsonb,
    default_budget INTEGER,
    is_eval_user BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS restaurants (
    id VARCHAR(32) PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    city VARCHAR(64) NOT NULL,
    cuisine VARCHAR(64) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    lat DOUBLE PRECISION NOT NULL,
    lng DOUBLE PRECISION NOT NULL,
    rating DOUBLE PRECISION NOT NULL,
    open_hours VARCHAR(64) NOT NULL DEFAULT '',
    is_open BOOLEAN NOT NULL DEFAULT TRUE,
    price_band INTEGER NOT NULL DEFAULT 2
);

CREATE TABLE IF NOT EXISTS dishes (
    id VARCHAR(32) PRIMARY KEY,
    restaurant_id VARCHAR(32) NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
    name VARCHAR(200) NOT NULL,
    veg_type VARCHAR(16) NOT NULL,
    jain_friendly BOOLEAN NOT NULL DEFAULT FALSE,
    spice_level INTEGER NOT NULL DEFAULT 0,
    allergens JSONB NOT NULL DEFAULT '[]'::jsonb,
    price INTEGER NOT NULL,
    prep_minutes INTEGER NOT NULL,
    rating DOUBLE PRECISION NOT NULL,
    is_available BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS carts (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id VARCHAR(32) REFERENCES restaurants(id) ON DELETE SET NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS cart_items (
    id VARCHAR(36) PRIMARY KEY,
    cart_id VARCHAR(36) NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
    dish_id VARCHAR(32) NOT NULL REFERENCES dishes(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL,
    unit_price_snapshot INTEGER NOT NULL,
    CONSTRAINT uq_cart_dish UNIQUE (cart_id, dish_id)
);

CREATE TABLE IF NOT EXISTS order_confirmations (
    id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    cart_id VARCHAR(36) NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
    restaurant_id VARCHAR(32) NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
    cart_version INTEGER NOT NULL,
    cart_fingerprint VARCHAR(64) NOT NULL,
    expected_total INTEGER NOT NULL,
    requires_high_value_ack BOOLEAN NOT NULL DEFAULT FALSE,
    high_value_acknowledged BOOLEAN NOT NULL DEFAULT FALSE,
    high_value_acknowledged_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ NOT NULL,
    is_used BOOLEAN NOT NULL DEFAULT FALSE,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS orders (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id VARCHAR(32) NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
    confirmation_id VARCHAR(64) UNIQUE NOT NULL REFERENCES order_confirmations(id) ON DELETE RESTRICT,
    items_snapshot JSONB NOT NULL,
    total_amount INTEGER NOT NULL,
    delivery_address VARCHAR(500) NOT NULL,
    eta_minutes INTEGER NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'PLACED',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    cancelled_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_users_email ON users (email);
CREATE INDEX IF NOT EXISTS ix_restaurants_city ON restaurants (city);
CREATE INDEX IF NOT EXISTS ix_restaurants_cuisine ON restaurants (cuisine);
CREATE INDEX IF NOT EXISTS ix_restaurants_is_open ON restaurants (is_open);
CREATE INDEX IF NOT EXISTS ix_dishes_restaurant_id ON dishes (restaurant_id);
CREATE INDEX IF NOT EXISTS ix_dishes_veg_type ON dishes (veg_type);
CREATE INDEX IF NOT EXISTS ix_dishes_jain_friendly ON dishes (jain_friendly);
CREATE INDEX IF NOT EXISTS ix_dishes_price ON dishes (price);
CREATE INDEX IF NOT EXISTS ix_orders_user_id ON orders (user_id);
CREATE INDEX IF NOT EXISTS ix_order_confirmations_user_id ON order_confirmations (user_id);

CREATE TABLE IF NOT EXISTS group_orders (
    code VARCHAR(16) PRIMARY KEY,
    host_user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id VARCHAR(32) NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
    status VARCHAR(24) NOT NULL DEFAULT 'OPEN',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS group_order_items (
    id VARCHAR(36) PRIMARY KEY,
    group_code VARCHAR(16) NOT NULL REFERENCES group_orders(code) ON DELETE CASCADE,
    member_name VARCHAR(80) NOT NULL,
    dish_id VARCHAR(32) NOT NULL REFERENCES dishes(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL DEFAULT 1,
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_group_orders_host_user_id ON group_orders (host_user_id);
CREATE INDEX IF NOT EXISTS ix_group_order_items_group_code ON group_order_items (group_code);

