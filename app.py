import os
import uuid
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

import logic as L

st.set_page_config(page_title="Bima Connect", page_icon="🛡️", layout="wide")
st.markdown("""<style>
[data-testid=stSidebar]{background:#F4F6FA;border-right:1px solid #E1E6EF}
[data-testid=stMetric]{background:#fff;border:1px solid #E1E6EF;border-radius:10px;padding:10px 16px}
h1,h2,h3{color:#12284C}
.pill{padding:2px 10px;border-radius:12px;font-size:12px;font-weight:600}
.ok{background:#E3F6EA;color:#14693A}.warn{background:#FFF4DB;color:#8A5A00}.bad{background:#FDE7E7;color:#A12222}.mute{background:#EEF1F6;color:#4A5873}
.step{display:inline-block;padding:4px 12px;margin-right:6px;border-radius:14px;font-size:13px;background:#EEF1F6;color:#4A5873}
.step.on{background:#12284C;color:#fff}
</style>""", unsafe_allow_html=True)

S = st.session_state
for k, v in {"page": "login", "user": None, "batches": [], "deliveries": [], "batch": None}.items():
    S.setdefault(k, v)

CREDS = {"EMP1001": ("Asha Menon", "comms@123"), "EMP1002": ("Rahul Verma", "comms@456")}
TYPES = {"new": "New Customer Message", "premium": "Policy Premium Due Reminder"}
STEPS = ["Select customers", "Compose", "Review & approve", "Schedule", "Send"]
PILL = {"Passed": "ok", "Passed with warnings": "warn", "Failed": "bad", "approved": "ok", "disapproved": "bad",
        "pending": "mute", "Delivered": "ok", "Pending": "warn"}


def pill(t, cls=None):
    return f"<span class='pill {cls or PILL.get(t, 'bad')}'>{t}</span>"


@st.cache_data
def customers():
    return L.load_customers(os.path.join(os.path.dirname(__file__), "data", "customers.csv"))


def get_client():
    key = S.get("api_key") or os.getenv("ANTHROPIC_API_KEY")
    if not key:
        try:
            key = st.secrets.get("ANTHROPIC_API_KEY")
        except Exception:
            key = None
    if not key:
        return None
    import anthropic
    return anthropic.Anthropic(api_key=key)


def go(page):
    S.page = page
    st.rerun()


def stepper(i):
    st.markdown("".join(f"<span class='step {'on' if n == i else ''}'>{n + 1}. {s}</span>" for n, s in enumerate(STEPS)),
                unsafe_allow_html=True)
    st.write("")


def as_date(x):
    return None if pd.isna(x) else pd.to_datetime(x).date()


def as_time(x):
    if x is None or (not isinstance(x, time) and pd.isna(x)):
        return None
    return x if isinstance(x, time) else pd.to_datetime(str(x)).time()


# ------------------------------------------------------------------ screens
def login():
    _, c, _ = st.columns([1, 1.2, 1])
    with c:
        st.title("🛡️ Bima Connect")
        st.caption("Outbound communication platform · Authorised communications team only")
        with st.form("login"):
            name = st.text_input("Employee Name")
            eid = st.text_input("Employee ID")
            pw = st.text_input("Login Passkey", type="password")
            if st.form_submit_button("Login", use_container_width=True, type="primary"):
                rec = CREDS.get(eid.strip().upper())
                if rec and rec[0].lower() == name.strip().lower() and rec[1] == pw:
                    S.user = {"name": rec[0], "id": eid.strip().upper(), "session": "SES-" + uuid.uuid4().hex[:8].upper()}
                    go("dashboard")
                st.error("Invalid name, ID or passkey.")
        st.caption("Demo credentials: Asha Menon · EMP1001 · comms@123")


def sidebar():
    u = S.user
    with st.sidebar:
        st.markdown(f"**{u['name']}**  \nEmployee ID: {u['id']}  \nSession: `{u['session']}`")
        st.divider()
        if st.button("➕ Create New Communication", use_container_width=True):
            S.batch = None
            go("dashboard")
        if st.button("📊 Delivery Status", use_container_width=True):
            go("status")
        if st.button("Logout", use_container_width=True):
            S.clear()
            st.rerun()
        st.divider()
        live = get_client() is not None
        st.markdown(pill("Live AI translation" if live else "Demo mode", "ok" if live else "warn"), unsafe_allow_html=True)
        with st.expander("API key"):
            S.api_key = st.text_input("Anthropic API key", type="password", value=S.get("api_key", ""))
            st.caption("Not stored. Or set ANTHROPIC_API_KEY / Streamlit secrets.")


def dashboard():
    st.title("What would you like to communicate today?")
    cols = st.columns(2)
    info = {"new": ("A. New Customer Message", "Welcome messages, policy updates and other announcements."),
            "premium": ("B. Policy Premium Due Reminder", "Reminders for premiums falling due in a date range.")}
    for col, (k, (t, d)) in zip(cols, info.items()):
        with col, st.container(border=True):
            st.subheader(t)
            st.write(d)
            if st.button("Start", key=f"start_{k}", type="primary"):
                S.batch = {"id": f"B{len(S.batches) + 1:03d}", "type": k, "msgs": [], "status": "draft"}
                go("select")
    if S.deliveries:
        d = pd.DataFrame(S.deliveries)
        st.divider()
        a, b, c = st.columns(3)
        a.metric("Batches sent this session", len(S.batches))
        b.metric("Messages processed", int((d["Status"] != "Pending").sum()))
        c.metric("Pending", int((d["Status"] == "Pending").sum()))


def select():
    b, df = S.batch, customers()
    stepper(0)
    st.header(TYPES[b["type"]])
    if b["type"] == "premium":
        lo = df["Premium Due Date"].min().date()
        c1, c2 = st.columns(2)
        start = c1.date_input("Start date", lo)
        end = c2.date_input("End date", lo + timedelta(days=30))
        view = df[(df["Premium Due Date"].dt.date >= start) & (df["Premium Due Date"].dt.date <= end)]
        sig = f"{start}{end}"
    else:
        ref = df["Join Date"].max()
        c1, c2 = st.columns(2)
        group = c1.selectbox("Customer group", ["New policyholders (joined in last 40 days)", "All customers",
                                                "English speakers", "Hindi speakers", "Tamil speakers"])
        types = c2.multiselect("Policy type", sorted(df["Policy Type"].unique()))
        view = df
        if group.startswith("New"):
            view = df[df["Join Date"] >= ref - timedelta(days=40)]
        elif group.endswith("speakers"):
            view = df[df["Preferred Language"] == group.split()[0]]
        if types:
            view = view[view["Policy Type"].isin(types)]
        sig = f"{group}{types}"
    cols = ["Customer Name", "Customer ID", "Policy Number", "Policy Type", "Policy Premium (INR)",
            "Premium Due Date", "Preferred Language", "Phone Number"]
    t = view[cols].copy()
    t["Premium Due Date"] = t["Premium Due Date"].dt.date
    t.insert(0, "Select", True)
    ed = st.data_editor(t, hide_index=True, use_container_width=True, disabled=cols, key=f"sel_{b['id']}_{sig}",
                        column_config={"Policy Premium (INR)": st.column_config.NumberColumn("Premium (₹)", format="₹%d"),
                                       "Premium Due Date": st.column_config.DateColumn(format="DD MMM YYYY"),
                                       "Phone Number": "Contact Number"})
    chosen = ed[ed["Select"]]["Customer ID"].tolist()
    st.caption(f"{len(chosen)} of {len(t)} customers selected")
    if st.button("Next: compose message →", type="primary", disabled=not chosen):
        b["cust_ids"] = chosen
        go("compose")


def compose():
    b, df = S.batch, customers()
    stepper(1)
    st.header("Compose message")
    mode = st.radio("How would you like to create the message?", ["Saved drafts", "Create new message"], horizontal=True)
    tname, default = None, ""
    if mode == "Saved drafts":
        tname = st.selectbox("Template", list(L.TEMPLATES[b["type"]]))
        default = L.TEMPLATES[b["type"]][tname]
    text = st.text_area("Message (write in English; Hindi and Tamil versions are generated live)", value=default,
                        height=140, key=f"txt_{b['id']}_{mode}_{tname}")
    st.caption("Placeholders: {name} {pol} {premium} {due} {policy_type}")
    bad = L.unknown_placeholders(text)
    if bad:
        st.error(f"Unknown placeholders: {', '.join('{' + x + '}' for x in bad)}")
    first = df[df["Customer ID"] == b["cust_ids"][0]].iloc[0]
    prev = L.fill(text, L.values_for(first))
    st.markdown("**Preview (first selected customer, English)**")
    st.info(prev or "Nothing to preview yet")
    info = L.sms_info(prev)
    st.caption(f"{info['chars']} characters · {info['encoding']} · ~{info['segments']} SMS segment(s) (estimate)")
    if st.button("Generate multilingual messages →", type="primary", disabled=bool(bad) or not text.strip()):
        rows = [df[df["Customer ID"] == c].iloc[0] for c in b["cust_ids"]]
        with st.spinner(f"Translating {len(rows)} messages..."):
            b["msgs"] = L.build_all(get_client(), text, tname, rows, b["type"])
        b["template"] = tname or "Custom message"
        b["gen"] = b.get("gen", 0) + 1  # fresh widget keys for each generation
        go("review")


def card(m, k, open_):
    text_key = f"tr_{k}"
    icon = {"approved": "✅", "disapproved": "❌", "pending": "🕒"}[m["decision"]]
    with st.expander(f"{icon} {m['name']} · {m['cust_id']} · {m['lang']}", expanded=open_):
        a, b = st.columns(2)
        a.markdown(f"**Policy:** {m['pol']}  \n**Language:** {m['lang']}")
        st.markdown("Original English message")
        st.info(m["source"])
        new = st.text_area("Translated / adapted message (editable)", value=m["translated"], key=text_key, height=120)
        m["translated"] = new
        if m["decision"] == "approved" and m["approved_text"] != new:
            m["decision"] = "pending"  # edited after approval -> must be re-approved
        v, s = L.check(m), L.sms_info(new)
        c1, c2, c3 = st.columns(3)
        c1.metric("Characters", s["chars"])
        c2.metric("Est. SMS segments", s["segments"], help="Estimate only")
        c3.metric("Encoding", s["encoding"])
        st.markdown("Validation: " + pill(v["status"]) + " &nbsp; Decision: " + pill(m["decision"]), unsafe_allow_html=True)
        for i in v["issues"]:
            st.error(i)
        for w in v["warnings"]:
            st.warning(w)
        x, y, _ = st.columns([1, 1, 4])
        if x.button("Approve", key=f"ap_{k}", type="primary", disabled=v["status"] == "Failed"):
            m["decision"], m["approved_text"] = "approved", new
            st.rerun()
        if y.button("Disapprove", key=f"di_{k}"):
            m["decision"], m["approved_text"] = "disapproved", None
            st.rerun()


def review():
    b = S.batch
    stepper(2)
    st.header("Review every message")
    ms = b["msgs"]
    n = {d: sum(m["decision"] == d for m in ms) for d in ("approved", "disapproved", "pending")}
    c = st.columns(4)
    c[0].metric("Total messages", len(ms))
    c[1].metric("Approved", n["approved"])
    c[2].metric("Disapproved", n["disapproved"])
    c[3].metric("Pending review", n["pending"])
    st.progress((len(ms) - n["pending"]) / max(len(ms), 1))
    firstp = next((i for i, m in enumerate(ms) if m["decision"] == "pending"), -1)
    for i, m in enumerate(ms):
        card(m, f"{b['id']}_{b.get('gen', 0)}_{m['cust_id']}", i == firstp)
    ok = n["pending"] == 0 and n["approved"] > 0
    if not ok:
        st.caption("Every message must be approved or disapproved before scheduling.")
    if st.button("Continue to scheduling →", type="primary", disabled=not ok):
        b["excluded"] = [{"Customer ID": m["cust_id"], "Customer Name": m["name"], "Policy Number": m["pol"],
                          "Language": m["lang"], "Reason": "Disapproved by employee",
                          "Recorded at": datetime.now().strftime("%d %b %Y %H:%M")} for m in ms if m["decision"] == "disapproved"]
        for m in ms:
            if m["decision"] == "approved" and m["sched_date"] is None:
                m["sched_date"], m["sched_time"] = date.today() + timedelta(days=1), time(10, 0)
        go("schedule")


def schedule():
    b = S.batch
    stepper(3)
    st.header("Scheduling and final review")
    ap = [m for m in b["msgs"] if m["decision"] == "approved"]
    t = pd.DataFrame([{"Customer Name": m["name"], "Customer ID": m["cust_id"], "Policy Number": m["pol"],
                       "Language": m["lang"], "Approved Message": m["translated"],
                       "Date": m["sched_date"], "Time": m["sched_time"]} for m in ap])
    ed = st.data_editor(t, hide_index=True, use_container_width=True, key=f"sch_{b['id']}",
                        disabled=["Customer Name", "Customer ID", "Policy Number", "Language", "Approved Message"],
                        column_config={"Date": st.column_config.DateColumn("Scheduled Delivery Date", format="DD MMM YYYY"),
                                       "Time": st.column_config.TimeColumn("Scheduled Delivery Time", format="hh:mm a", step=60),
                                       "Approved Message": st.column_config.TextColumn(width="large")})
    for m, (_, r) in zip(ap, ed.iterrows()):
        m["sched_date"], m["sched_time"] = as_date(r["Date"]), as_time(r["Time"])
    done = sum(L.eligible(m) for m in ap)
    c = st.columns(3)
    c[0].metric("Total approved", len(ap))
    c[1].metric("Total scheduled", done)
    c[2].metric("Total excluded", len(b["excluded"]))
    if done < len(ap):
        st.warning("Set a date and time for every message.")
    if st.button("Review & send →", type="primary", disabled=done < len(ap)):
        go("confirm")


def confirm():
    b = S.batch
    stepper(4)
    st.header("Confirm and send")
    ap = [m for m in b["msgs"] if L.eligible(m)]
    c = st.columns(3)
    c[0].metric("Messages to send", len(ap))
    c[1].metric("Excluded (disapproved)", len(b["excluded"]))
    c[2].metric("Languages", ", ".join(sorted({m["lang"] for m in ap})))
    st.warning("Prototype: delivery is simulated. No real SMS is sent.")
    a, z, _ = st.columns([1, 1, 4])
    if a.button("Confirm & Send", type="primary", disabled=b["status"] == "sent" or not ap):
        now = datetime.now()
        for m in ap:  # only messages passing the approval gate reach here
            sched = datetime.combine(m["sched_date"], m["sched_time"])
            stt, why = L.simulate_delivery(m, sched, now)
            S.deliveries.append({"Batch": b["id"], "Customer Name": m["name"], "Customer ID": m["cust_id"],
                                 "Policy Number": m["pol"], "Message Type": TYPES[b["type"]], "Language": m["lang"],
                                 "Scheduled": sched, "Processed": now if stt != "Pending" else None,
                                 "Status": stt, "Failure Reason": why, "_m": m})
        b.update(status="sent", sent_at=now, n_sent=len(ap))
        S.batches.append(b)
        go("status")
    if z.button("← Back"):
        go("schedule")


def status():
    st.title("Delivery status")
    if not S.deliveries:
        st.info("No messages have been sent in this session yet.")
        return
    d = pd.DataFrame(S.deliveries)
    if (d["Status"] == "Pending").any() and st.button("⏩ Simulate time passing (process pending)"):
        for r in S.deliveries:
            if r["Status"] == "Pending":
                r["Status"], r["Failure Reason"] = L.simulate_delivery(r["_m"], r["Scheduled"], r["Scheduled"])
                r["Processed"] = datetime.now()
        st.rerun()
    c1, c2, c3, c4 = st.columns(4)
    f = st.columns(4)
    st_f = f[0].multiselect("Delivery status", ["Delivered", "Failed", "Pending"])
    ty_f = f[1].multiselect("Message type", sorted(d["Message Type"].unique()))
    lg_f = f[2].multiselect("Language", L.LANGS)
    dr = f[3].date_input("Scheduled date range", value=(), help="Leave empty for all")
    if st_f: d = d[d["Status"].isin(st_f)]
    if ty_f: d = d[d["Message Type"].isin(ty_f)]
    if lg_f: d = d[d["Language"].isin(lg_f)]
    if len(dr) == 2: d = d[(d["Scheduled"].dt.date >= dr[0]) & (d["Scheduled"].dt.date <= dr[1])]
    c1.metric("Total processed", int((d["Status"] != "Pending").sum()))
    c2.metric("Delivered", int((d["Status"] == "Delivered").sum()))
    c3.metric("Failed", int((d["Status"] == "Failed").sum()))
    c4.metric("Pending", int((d["Status"] == "Pending").sum()))
    show = d.drop(columns=["_m"]).rename(columns={"Scheduled": "Scheduled Delivery", "Processed": "Actual Processing Time"})
    st.dataframe(show, hide_index=True, use_container_width=True,
                 column_config={"Scheduled Delivery": st.column_config.DatetimeColumn(format="DD MMM YYYY, hh:mm a"),
                                "Actual Processing Time": st.column_config.DatetimeColumn(format="DD MMM YYYY, hh:mm:ss a")})
    if st.button("Start New Communication", type="primary"):
        S.batch = None
        go("dashboard")
    st.subheader("Batch history")
    for b in reversed(S.batches):
        with st.expander(f"{b['id']} · {TYPES[b['type']]} · {b['template']} · {b['n_sent']} sent · {b['sent_at']:%d %b %H:%M}"):
            if b["excluded"]:
                st.markdown("Excluded (disapproved) messages")
                st.dataframe(pd.DataFrame(b["excluded"]), hide_index=True, use_container_width=True)
            else:
                st.caption("No messages were excluded.")


# ------------------------------------------------------------------ router
if S.user is None:
    login()
else:
    sidebar()
    if S.batch is None and S.page not in ("dashboard", "status"):
        S.page = "dashboard"
    {"dashboard": dashboard, "select": select, "compose": compose, "review": review,
     "schedule": schedule, "confirm": confirm, "status": status}[S.page]()
