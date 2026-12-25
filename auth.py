"""User authentication: sign up, sign in and sign out.

Users are stored in a local SQLite file (users.db). Passwords are never saved
in plain text: each one is hashed with PBKDF2-HMAC-SHA256 and a random salt.
"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime

import streamlit as st
from packaging.version import Version

# 'width="stretch"' replaces 'use_container_width' in newer Streamlit versions
if Version(st.__version__) >= Version("1.55.0"):
    WIDE = {"width": "stretch"}
else:
    WIDE = {"use_container_width": True}

DB_PATH = "users.db"
PBKDF2_ROUNDS = 200_000
MAX_ATTEMPTS = 5          # failed sign-ins allowed ...
LOCK_SECONDS = 300        # ... before the account is locked for 5 minutes

USER_ID_RULE = re.compile(r"^[A-Za-z0-9_.-]{3,20}$")


# ----------------------------------------------------------------------
# Database
# ----------------------------------------------------------------------
def _db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS users (
               user_id      TEXT PRIMARY KEY COLLATE NOCASE,
               full_name    TEXT NOT NULL,
               salt         TEXT NOT NULL,
               pw_hash      TEXT NOT NULL,
               created_at   TEXT NOT NULL,
               last_login   TEXT,
               failed       INTEGER NOT NULL DEFAULT 0,
               locked_until REAL NOT NULL DEFAULT 0
           )"""
    )
    return con


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                               bytes.fromhex(salt), PBKDF2_ROUNDS).hex()


def _now():
    return datetime.now().strftime("%d %b %Y, %H:%M")


# ----------------------------------------------------------------------
# Account actions
# ----------------------------------------------------------------------
def create_user(user_id, full_name, password, confirm):
    """Return (ok, message)."""
    user_id, full_name = user_id.strip(), full_name.strip()
    if not full_name:
        return False, "Please enter your full name."
    if not USER_ID_RULE.match(user_id):
        return False, ("User ID must be 3 to 20 characters: letters, numbers, "
                       "dot, dash or underscore (no spaces).")
    if len(password) < 6:
        return False, "Password must be at least 6 characters long."
    if password != confirm:
        return False, "The two passwords do not match."

    salt = secrets.token_hex(16)
    try:
        with _db() as con:
            con.execute(
                "INSERT INTO users (user_id, full_name, salt, pw_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, full_name, salt, _hash(password, salt), _now()))
    except sqlite3.IntegrityError:
        return False, "This User ID is already taken. Please choose another one."
    return True, "Account created. You can now sign in."


def check_login(user_id, password):
    """Return (user_row_or_None, message)."""
    user_id = user_id.strip()
    if not user_id or not password:
        return None, "Enter both your User ID and password."

    with _db() as con:
        row = con.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            _hash(password, "00" * 16)          # keeps timing similar for unknown IDs
            return None, "Incorrect User ID or password."

        wait = row["locked_until"] - time.time()
        if wait > 0:
            return None, f"Too many failed attempts. Try again in {int(wait // 60) + 1} minute(s)."

        if hmac.compare_digest(_hash(password, row["salt"]), row["pw_hash"]):
            previous = row["last_login"]
            con.execute("UPDATE users SET failed = 0, locked_until = 0, last_login = ? "
                        "WHERE user_id = ?", (_now(), row["user_id"]))
            user = dict(row)
            user["previous_login"] = previous
            return user, "OK"

        failed = row["failed"] + 1
        locked = time.time() + LOCK_SECONDS if failed >= MAX_ATTEMPTS else 0
        con.execute("UPDATE users SET failed = ?, locked_until = ? WHERE user_id = ?",
                    (0 if locked else failed, locked, row["user_id"]))
        if locked:
            return None, "Too many failed attempts. The account is locked for 5 minutes."
        return None, f"Incorrect User ID or password. ({MAX_ATTEMPTS - failed} attempt(s) left)"


def change_password(user_id, old, new, confirm):
    """Return (ok, message)."""
    user, msg = check_login(user_id, old)
    if user is None:
        return False, "Your current password is incorrect."
    if len(new) < 6:
        return False, "The new password must be at least 6 characters long."
    if new != confirm:
        return False, "The new passwords do not match."
    salt = secrets.token_hex(16)
    with _db() as con:
        con.execute("UPDATE users SET salt = ?, pw_hash = ? WHERE user_id = ?",
                    (salt, _hash(new, salt), user_id))
    return True, "Password changed successfully."


# ----------------------------------------------------------------------
# Session helpers
# ----------------------------------------------------------------------
def current_user():
    return st.session_state.get("auth_user")


def sign_out():
    """Clear the user and all analysis data, then return to the sign-in screen."""
    for key in list(st.session_state.keys()):
        del st.session_state[key]


# ----------------------------------------------------------------------
# Sign-in screen
# ----------------------------------------------------------------------
def login_screen(app_title, tagline, institution):
    """Draw the sign-in / sign-up page. Returns True when a user is signed in."""
    if current_user():
        return True

    _, mid, _ = st.columns([1, 1.25, 1])
    with mid:
        st.markdown(
            f"""
<div class="login-brand">
  <div class="login-logo">DG</div>
  <h1>{app_title}</h1>
  <p>{tagline}</p>
</div>
""",
            unsafe_allow_html=True,
        )

        tab_in, tab_up = st.tabs(["Sign in", "Create account"])

        with tab_in:
            with st.form("signin_form", border=False):
                uid = st.text_input("User ID", placeholder="Enter your User ID")
                pw = st.text_input("Password", type="password", placeholder="Enter your password")
                go = st.form_submit_button("Sign in", type="primary", **WIDE)
            if go:
                user, msg = check_login(uid, pw)
                if user:
                    st.session_state.auth_user = user
                    st.rerun()
                else:
                    st.error(msg)
            st.caption("New here? Open the **Create account** tab first.")

        with tab_up:
            with st.form("signup_form", border=False):
                name = st.text_input("Full name", placeholder="e.g. Ayesha Khan")
                new_id = st.text_input("Choose a User ID", placeholder="3 to 20 characters, no spaces")
                p1 = st.text_input("Password", type="password", key="su_p1",
                                   placeholder="At least 6 characters")
                p2 = st.text_input("Confirm password", type="password", key="su_p2")
                go2 = st.form_submit_button("Create account", type="primary", **WIDE)
            if go2:
                ok, msg = create_user(new_id, name, p1, p2)
                (st.success if ok else st.error)(msg)

        st.markdown(f"<div class='login-foot'>{institution}</div>", unsafe_allow_html=True)
    return False
