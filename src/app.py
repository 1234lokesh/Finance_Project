# # src/app.py
# from __future__ import annotations

# import io
# import os
# import re
# from datetime import datetime
# from pathlib import Path
# from typing import Iterable, Optional

# import pandas as pd
# import plotly.express as px
# import streamlit as st

# # Import DB reliably whether Streamlit runs this as a script or module
# try:
#     from src.db import DB
# except ModuleNotFoundError:
#     # Add project root to path when run in odd environments
#     ROOT = Path(__file__).resolve().parents[1]
#     import sys

#     sys.path.insert(0, str(ROOT))
#     from src.db import DB

# # ----- Page config -----
# st.set_page_config(page_title="Budget Buddy Lite", page_icon="💸", layout="wide")

# # ----- Paths & DB init -----
# ROOT = Path(__file__).resolve().parents[1]
# DEFAULT_DB = ROOT / "data" / "finance.db"

# if "db" not in st.session_state:
#     os.makedirs(DEFAULT_DB.parent, exist_ok=True)
#     st.session_state.db = DB(str(DEFAULT_DB))
#     st.session_state.db.init_schema()
# db: DB = st.session_state.db


# # ----- Helpers -----
# def _coalesce_col(df: pd.DataFrame, names: Iterable[str]) -> Optional[str]:
#     for n in names:
#         if n in df.columns:
#             return n
#     return None


# def _to_amount(series: pd.Series) -> pd.Series:
#     """
#     Convert a string/number series to float amounts.
#     Supports $, commas, parentheses for negatives.
#     """
#     def parse_one(x):
#         if pd.isna(x):
#             return 0.0
#         s = str(x).strip()
#         if s == "":
#             return 0.0
#         negative = False
#         if s.startswith("(") and s.endswith(")"):
#             negative = True
#             s = s[1:-1]
#         s = s.replace("$", "").replace(",", "")
#         try:
#             v = float(s)
#         except ValueError:
#             # As a last resort, try to extract digits and a decimal
#             m = re.search(r"-?\d+(?:\.\d+)?", s)
#             v = float(m.group(0)) if m else 0.0
#         return -v if negative else v

#     return series.apply(parse_one).astype(float)


# def parse_uploaded_csv(file) -> pd.DataFrame:
#     """
#     Ingest uploaded CSV and normalize to columns:
#     [date, description, merchant, amount, account, category]
#     Supports either 'amount' column, or 'debit'/'credit' pairs.
#     Tries common alternate column names for date/description.
#     """
#     df = pd.read_csv(file, dtype=str, engine="python")
#     df.columns = [c.strip().lower() for c in df.columns]

#     # Find date column
#     date_col = _coalesce_col(
#         df,
#         ["date", "transaction date", "posted date", "posting date"],
#     )
#     desc_col = _coalesce_col(
#         df,
#         ["description", "memo", "details", "narrative", "payee", "name"],
#     )
#     merchant_col = _coalesce_col(df, ["merchant", "payee", "name"])
#     account_col = _coalesce_col(df, ["account", "account name", "account number"])
#     amount_col = _coalesce_col(df, ["amount", "amt", "transaction amount", "value"])

#     debit_col = _coalesce_col(df, ["debit", "withdrawal", "outflow", "out"])
#     credit_col = _coalesce_col(df, ["credit", "deposit", "inflow", "in"])

#     if not date_col or not desc_col:
#         raise ValueError(
#             "CSV must include date and description columns. Try renaming columns to 'date' and 'description'."
#         )

#     # Compute signed amount
#     if amount_col:
#         amounts = _to_amount(df[amount_col])
#     elif debit_col and credit_col:
#         debit = _to_amount(df[debit_col])
#         credit = _to_amount(df[credit_col])
#         # expenses negative, income positive
#         amounts = credit.fillna(0.0) - debit.fillna(0.0)
#     else:
#         raise ValueError(
#             "CSV must include 'amount' or both 'debit' and 'credit' columns."
#         )

#     out = pd.DataFrame(
#         {
#             "date": pd.to_datetime(df[date_col], errors="coerce").dt.strftime(
#                 "%Y-%m-%d"
#             ),
#             "description": df[desc_col].fillna("").astype(str),
#             "merchant": df[merchant_col].fillna("").astype(str)
#             if merchant_col
#             else "",
#             "amount": amounts,
#             "account": df[account_col].fillna("").astype(str) if account_col else "",
#         }
#     )
#     out = out.dropna(subset=["date"])
#     if "category" in df.columns:
#         out["category"] = df["category"].fillna("").replace("", "Uncategorized")
#     else:
#         out["category"] = "Uncategorized"

#     # Keep stable column order
#     return out[["date", "description", "merchant", "amount", "account", "category"]]


# def apply_rules_to_df(df: pd.DataFrame, rules_df: pd.DataFrame) -> pd.DataFrame:
#     """
#     Apply rules in priority order. Only fills rows where category == 'Uncategorized'.
#     """
#     if df.empty or rules_df.empty:
#         return df

#     df = df.copy()
#     text = (df["description"].fillna("") + " " + df["merchant"].fillna("")).str.lower()
#     categorized = df["category"].fillna("Uncategorized").ne("Uncategorized")

#     for _, r in rules_df.sort_values(["priority", "id"]).iterrows():
#         pat = str(r["pattern"])
#         cat = str(r["category"])
#         is_regex = bool(r["is_regex"])
#         try:
#             if is_regex:
#                 mask = text.str.contains(pat, case=False, regex=True, na=False)
#             else:
#                 mask = text.str.contains(re.escape(pat.lower()), case=False, regex=True, na=False)
#         except re.error:
#             # Skip invalid regex patterns
#             continue
#         to_update = mask & ~categorized
#         df.loc[to_update, "category"] = cat
#         categorized = df["category"].ne("Uncategorized")
#     return df


# def month_str(dt: Optional[datetime] = None) -> str:
#     return (dt or datetime.today()).strftime("%Y-%m")


# def spend_amount_series(df: pd.DataFrame) -> pd.Series:
#     """
#     Convert signed amounts to positive 'spend' for charts.
#     """
#     return df["amount"].apply(lambda x: -float(x) if float(x) < 0 else 0.0)


# # ----- UI -----
# st.title("💸 Budget Buddy Lite")

# tab1, tab2, tab3 = st.tabs(["Upload & Rules", "Transactions", "Budgets & Dashboard"])

# # ============ Tab 1: Upload & Rules ============
# with tab1:
#     st.subheader("Upload Transactions")
#     uploaded = st.file_uploader(
#         "Upload CSV (supports date/description/amount; optional merchant/account/category).",
#         type=["csv"],
#     )
#     if uploaded is not None:
#         try:
#             df = parse_uploaded_csv(uploaded)
#             rules_df = db.list_rules()
#             df_suggested = apply_rules_to_df(df, rules_df)
#             st.write("Preview (first 20 rows):")
#             st.dataframe(df_suggested.head(20), use_container_width=True)
#             if st.button("Import transactions"):
#                 inserted = db.upsert_transactions(df_suggested)
#                 st.success(f"Imported {inserted} new transactions.")
#         except Exception as e:
#             st.error(f"Import failed: {e}")

#     st.divider()
#     st.subheader("Categorization Rules")
#     rules = db.list_rules()
#     st.dataframe(rules, use_container_width=True, height=240)

#     with st.form("add_rule"):
#         c1, c2, c3, c4 = st.columns([3, 3, 1, 1])
#         with c1:
#             pattern = st.text_input(
#                 "Pattern (e.g., 'uber' or regex)",
#                 placeholder="e.g., UBER|LYFT",
#                 help="Use plain text or enable Regex for advanced matching.",
#             )
#         with c2:
#             category = st.text_input(
#                 "Category",
#                 placeholder="Transport",
#             )
#         with c3:
#             is_regex = st.checkbox("Regex?", value=False)
#         with c4:
#             priority = st.number_input(
#                 "Priority", min_value=1, max_value=999, value=100, step=1
#             )
#         add = st.form_submit_button("Add rule")
#         if add:
#             if not pattern or not category:
#                 st.warning("Please provide both Pattern and Category.")
#             else:
#                 try:
#                     db.add_rule(pattern, category, is_regex, int(priority))
#                     st.success("Rule added.")
#                     st.rerun()
#                 except Exception as e:
#                     st.error(f"Failed to add rule: {e}")

#     colA, colB = st.columns([1, 1])
#     with colA:
#         rule_id_to_del = st.text_input("Delete rule by ID")
#         if st.button("Delete rule"):
#             if rule_id_to_del.strip().isdigit():
#                 try:
#                     db.delete_rule(int(rule_id_to_del.strip()))
#                     st.success("Rule deleted.")
#                     st.rerun()
#                 except Exception as e:
#                     st.error(f"Delete failed: {e}")
#             else:
#                 st.warning("Enter a numeric Rule ID.")
#     with colB:
#         if st.button("Apply rules to existing 'Uncategorized' transactions"):
#             try:
#                 tx_all = db.fetch_transactions()
#                 uncat = tx_all[tx_all["category"].eq("Uncategorized")]
#                 updated = apply_rules_to_df(uncat, db.list_rules())
#                 changed = updated[updated["category"].ne("Uncategorized")]
#                 id_to_cat = dict(zip(changed["id"], changed["category"]))
#                 db.update_categories(id_to_cat)
#                 st.success(f"Updated {len(id_to_cat)} transactions.")
#             except Exception as e:
#                 st.error(f"Apply failed: {e}")

# # ============ Tab 2: Transactions ============
# with tab2:
#     st.subheader("Transactions")
#     months = db.distinct_months()
#     selected_month = st.selectbox(
#         "Filter by month", options=months or [month_str()], index=0
#     )
#     tx = db.fetch_transactions(month=selected_month)
#     st.caption(f"{len(tx)} transactions in {selected_month}")

#     if len(tx) > 0:
#         # Restrict to visible columns
#         view_cols = ["id", "date", "description", "merchant", "amount", "account", "category"]
#         editable = tx[view_cols].copy()

#         edited = st.data_editor(
#             editable,
#             hide_index=True,
#             column_config={
#                 "category": st.column_config.TextColumn("category", help="Edit category name"),
#                 "amount": st.column_config.NumberColumn("amount", help="Signed: negative = spend, positive = income"),
#             },
#             use_container_width=True,
#             height=460,
#         )

#         if st.button("Save category changes"):
#             # Diff old vs new by id
#             merged = editable[["id", "category"]].merge(
#                 edited[["id", "category"]],
#                 on="id",
#                 suffixes=("_old", "_new"),
#                 how="inner",
#             )
#             changed = merged[merged["category_old"] != merged["category_new"]]
#             id_to_cat = dict(zip(changed["id"], changed["category_new"]))
#             n = db.update_categories(id_to_cat)
#             st.success(f"Saved {n} updates.")
#             st.rerun()

#         csv_data = tx.to_csv(index=False).encode("utf-8")
#         st.download_button(
#             "Download cleaned CSV",
#             data=csv_data,
#             file_name=f"transactions_{selected_month}.csv",
#             mime="text/csv",
#         )
#     else:
#         st.info("No transactions yet. Upload some on the first tab.")

# # ============ Tab 3: Budgets & Dashboard ============
# with tab3:
#     st.subheader("Budgets & Dashboard")

#     months = db.distinct_months()
#     m = st.selectbox("Month", options=months or [month_str()], index=0)
#     tx = db.fetch_transactions(month=m)

#     if tx.empty:
#         st.info("No data for this month yet.")
#     else:
#         # Aggregate spend by category (expenses positive for charting)
#         cat_spend = (
#             tx.assign(spend=spend_amount_series(tx))
#             .groupby("category", as_index=False)["spend"]
#             .sum()
#             .sort_values("spend", ascending=False)
#         )

#         # Budgets
#         budget_map = db.get_budget_map(m)
#         cat_spend["budget"] = cat_spend["category"].map(budget_map).fillna(0.0)
#         cat_spend["remaining"] = cat_spend["budget"] - cat_spend["spend"]

#         st.write("Budgets (set per category)")
#         for _, row in cat_spend.iterrows():
#             c1, c2, c3, c4 = st.columns([3, 2, 2, 2])
#             with c1:
#                 st.write(row["category"])
#             with c2:
#                 st.write(f"Spend: ${row['spend']:.2f}")
#             with c3:
#                 new_b = st.number_input(
#                     f"Budget for {row['category']}",
#                     value=float(row["budget"]),
#                     step=50.0,
#                     key=f"b_{row['category']}_{m}",
#                 )
#             with c4:
#                 if st.button(f"Save {row['category']}", key=f"s_{row['category']}_{m}"):
#                     db.upsert_budget(row["category"], m, new_b)
#                     st.success("Saved")

#         st.divider()

#         c1, c2 = st.columns([1, 1])
#         with c1:
#             fig = px.bar(
#                 cat_spend,
#                 x="category",
#                 y=["spend", "budget"],
#                 barmode="group",
#                 title=f"Spend vs Budget — {m}",
#             )
#             st.plotly_chart(fig, use_container_width=True)
#         with c2:
#             pie = px.pie(
#                 cat_spend, names="category", values="spend", title=f"Category breakdown — {m}"
#             )
#             st.plotly_chart(pie, use_container_width=True)

#         # Monthly trend across all data
#         all_tx = db.fetch_transactions()
#         if not all_tx.empty:
#             df_trend = (
#                 all_tx.assign(month=all_tx["date"].str.slice(0, 7), spend=spend_amount_series(all_tx))
#                 .groupby("month", as_index=False)["spend"]
#                 .sum()
#                 .sort_values("month")
#             )
#             line = px.line(df_trend, x="month", y="spend", title="Monthly spend trend")
#             st.plotly_chart(line, use_container_width=True)



# src/app.py
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

import pandas as pd
import plotly.express as px
import streamlit as st

# Import DB reliably whether Streamlit runs this as a script or module
try:
    from src.db import DB
except ModuleNotFoundError:
    ROOT = Path(__file__).resolve().parents[1]
    import sys

    sys.path.insert(0, str(ROOT))
    from src.db import DB

# ---------- Page config ----------
st.set_page_config(
    page_title="Budget Buddy Lite",
    page_icon="💸",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Global plotly styling aligned with Streamlit theme
theme_base = st.get_option("theme.base")
px.defaults.template = "plotly_dark" if theme_base == "dark" else "plotly_white"
px.defaults.color_discrete_sequence = [
    "#14b8a6", "#6366f1", "#f59e0b", "#ef4444", "#22c55e",
    "#f472b6", "#06b6d4", "#a78bfa", "#eab308", "#fb7185",
]

# Subtle CSS polish
st.markdown(
    """
    <style>
    .block-container { padding-top: 1rem; }
    h1, h2, h3, h4 { letter-spacing: .3px; }
    .bb-subtitle {
      letter-spacing: .2px; text-transform: uppercase; font-size: .85rem; opacity: .8; margin-bottom: .2rem;
    }
    .bb-card {
      background: linear-gradient(135deg, rgba(20,184,166,.12), rgba(99,102,241,.12));
      border: 1px solid rgba(148,163,184,.25);
      padding: 1rem 1.2rem; border-radius: 14px; box-shadow: 0 1px 3px rgba(0,0,0,.25); margin-bottom: .6rem;
    }
    .bb-chip {
      display: inline-block; padding: .2rem .6rem; border-radius: 999px; font-size: .8rem;
      border: 1px solid rgba(148,163,184,.3); background: rgba(148,163,184,.12); margin-right: .3rem;
    }
    .bb-pos { color: #22c55e; }
    .bb-neg { color: #ef4444; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------- Paths & DB init ----------
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "finance.db"

if "db" not in st.session_state:
    os.makedirs(DEFAULT_DB.parent, exist_ok=True)
    st.session_state.db = DB(str(DEFAULT_DB))
    st.session_state.db.init_schema()
db: DB = st.session_state.db


# ---------- Helpers ----------
def _coalesce_col(df: pd.DataFrame, names: Iterable[str]) -> Optional[str]:
    for n in names:
        if n in df.columns:
            return n
    return None


def _to_amount(series: pd.Series) -> pd.Series:
    def parse_one(x):
        if pd.isna(x):
            return 0.0
        s = str(x).strip()
        if s == "":
            return 0.0
        negative = False
        if s.startswith("(") and s.endswith(")"):
            negative = True
            s = s[1:-1]
        s = s.replace("$", "").replace(",", "")
        try:
            v = float(s)
        except ValueError:
            m = re.search(r"-?\d+(?:\.\d+)?", s)
            v = float(m.group(0)) if m else 0.0
        return -v if negative else v

    return series.apply(parse_one).astype(float)


def parse_uploaded_csv(file) -> pd.DataFrame:
    """
    Normalize uploaded CSV to:
    [date, description, merchant, amount, account, category]
    """
    df = pd.read_csv(file, dtype=str, engine="python")
    df.columns = [c.strip().lower() for c in df.columns]

    date_col = _coalesce_col(df, ["date", "transaction date", "posted date", "posting date"])
    desc_col = _coalesce_col(df, ["description", "memo", "details", "narrative", "payee", "name"])
    merchant_col = _coalesce_col(df, ["merchant", "payee", "name"])
    account_col = _coalesce_col(df, ["account", "account name", "account number"])
    amount_col = _coalesce_col(df, ["amount", "amt", "transaction amount", "value"])

    debit_col = _coalesce_col(df, ["debit", "withdrawal", "outflow", "out"])
    credit_col = _coalesce_col(df, ["credit", "deposit", "inflow", "in"])

    if not date_col or not desc_col:
        raise ValueError("CSV must include date and description columns.")

    if amount_col:
        amounts = _to_amount(df[amount_col])
    elif debit_col and credit_col:
        debit = _to_amount(df[debit_col])
        credit = _to_amount(df[credit_col])
        amounts = credit.fillna(0.0) - debit.fillna(0.0)
    else:
        raise ValueError("CSV must include 'amount' or both 'debit' and 'credit'.")

    out = pd.DataFrame(
        {
            "date": pd.to_datetime(df[date_col], errors="coerce").dt.strftime("%Y-%m-%d"),
            "description": df[desc_col].fillna("").astype(str),
            "merchant": df[merchant_col].fillna("").astype(str) if merchant_col else "",
            "amount": amounts,
            "account": df[account_col].fillna("").astype(str) if account_col else "",
        }
    )
    out = out.dropna(subset=["date"])
    out["category"] = (
        df["category"].fillna("").replace("", "Uncategorized") if "category" in df.columns else "Uncategorized"
    )
    return out[["date", "description", "merchant", "amount", "account", "category"]]


def apply_rules_to_df(df: pd.DataFrame, rules_df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply rules in priority order. Only fills rows where category == 'Uncategorized'.
    """
    if df.empty or rules_df.empty:
        return df

    df = df.copy()
    text = (df["description"].fillna("") + " " + df["merchant"].fillna("")).str.lower()
    categorized = df["category"].fillna("Uncategorized").ne("Uncategorized")

    for _, r in rules_df.sort_values(["priority", "id"]).iterrows():
        pat = str(r["pattern"])
        cat = str(r["category"])
        is_regex = bool(r["is_regex"])
        try:
            if is_regex:
                mask = text.str.contains(pat, case=False, regex=True, na=False)
            else:
                mask = text.str.contains(re.escape(pat.lower()), case=False, regex=True, na=False)
        except re.error:
            continue
        to_update = mask & ~categorized
        df.loc[to_update, "category"] = cat
        categorized = df["category"].ne("Uncategorized")
    return df


def month_str(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.today()).strftime("%Y-%m")


def spend_amount_series(df: pd.DataFrame) -> pd.Series:
    """Convert signed amounts to positive spend for charts."""
    return df["amount"].apply(lambda x: -float(x) if float(x) < 0 else 0.0)


def currency(x: float) -> str:
    try:
        return f"${x:,.2f}"
    except Exception:
        return "$0.00"


def monthly_kpis(df: pd.DataFrame) -> tuple[float, float, float]:
    """Return (spend_positive, income_positive, net)."""
    if df.empty:
        return 0.0, 0.0, 0.0
    spend = -df.loc[df["amount"] < 0, "amount"].sum()
    income = df.loc[df["amount"] > 0, "amount"].sum()
    net = income - spend
    return float(spend), float(income), float(net)


# ---------- Sidebar (global quick actions) ----------
with st.sidebar:
    st.markdown("### Controls")
    months_sidebar = db.distinct_months()
    default_month = months_sidebar[0] if months_sidebar else month_str()
    selected_month_global = st.selectbox("Active month", options=months_sidebar or [default_month], index=0, key="global_month")

    st.markdown("---")
    st.markdown("### Quick actions")
    if st.button("Apply rules to all Uncategorized", type="primary"):
        try:
            tx_all = db.fetch_transactions()
            uncat = tx_all[tx_all["category"].eq("Uncategorized")]
            updated = apply_rules_to_df(uncat, db.list_rules())
            changed = updated[updated["category"].ne("Uncategorized")]
            id_to_cat = dict(zip(changed["id"], changed["category"]))
            db.update_categories(id_to_cat)
            st.success(f"Updated {len(id_to_cat)} transactions.")
        except Exception as e:
            st.error(f"Apply failed: {e}")

# ---------- Title ----------
st.title("💸 Budget Buddy Lite")
st.caption("A cleaner, faster way to import, categorize, and plan your spending.")


tab1, tab2, tab3 = st.tabs(["Upload & Rules", "Transactions", "Dashboard & Budgets"])

# ============ Tab 1: Upload & Rules ============
with tab1:
    st.subheader("Upload Transactions")

    c1, c2 = st.columns([3, 1])
    with c1:
        uploaded = st.file_uploader(
            "Upload CSV (supports date/description/amount; optional merchant/account/category).",
            type=["csv"],
        )
    with c2:
        # Offer a CSV template for convenience
        template_csv = "date,description,merchant,amount,account\n2025-08-01,Sample Rent,Landlord,-1200.00,Checking\n"
        st.download_button(
            "Download CSV template",
            data=template_csv.encode("utf-8"),
            file_name="template_transactions.csv",
            mime="text/csv",
        )

    if uploaded is not None:
        try:
            df = parse_uploaded_csv(uploaded)
            rules_df = db.list_rules()
            df_suggested = apply_rules_to_df(df, rules_df)
            st.markdown("Preview (first 20 rows):")
            st.dataframe(
                df_suggested.head(20),
                use_container_width=True,
                height=320,
            )
            if st.button("Import transactions", type="primary"):
                inserted = db.upsert_transactions(df_suggested)
                st.success(f"Imported {inserted} new transactions.")
        except Exception as e:
            st.error(f"Import failed: {e}")

    st.divider()

    st.subheader("Categorization Rules")
    with st.expander("Existing rules", expanded=True):
        rules = db.list_rules()
        st.dataframe(rules, use_container_width=True, height=240)

    st.markdown("<div class='bb-subtitle'>Add new rule</div>", unsafe_allow_html=True)
    with st.form("add_rule"):
        c1, c2, c3, c4 = st.columns([3, 3, 1, 1])
        with c1:
            pattern = st.text_input(
                "Pattern (e.g., 'uber' or regex)",
                placeholder="e.g., UBER|LYFT",
                help="Use plain text or enable Regex for advanced matching.",
            )
        with c2:
            category = st.text_input("Category", placeholder="Transport")
        with c3:
            is_regex = st.checkbox("Regex?", value=False)
        with c4:
            priority = st.number_input("Priority", min_value=1, max_value=999, value=100, step=1)
        add = st.form_submit_button("Add rule", type="primary")
        if add:
            if not pattern or not category:
                st.warning("Please provide both Pattern and Category.")
            else:
                try:
                    # quick validate regex if checked
                    if is_regex:
                        re.compile(pattern)
                    db.add_rule(pattern, category, is_regex, int(priority))
                    st.success("Rule added.")
                    st.rerun()
                except re.error:
                    st.error("Invalid regex pattern.")
                except Exception as e:
                    st.error(f"Failed to add rule: {e}")

    colA, colB = st.columns([1, 1])
    with colA:
        rule_id_to_del = st.text_input("Delete rule by ID")
        if st.button("Delete rule"):
            if rule_id_to_del.strip().isdigit():
                try:
                    db.delete_rule(int(rule_id_to_del.strip()))
                    st.success("Rule deleted.")
                    st.rerun()
                except Exception as e:
                    st.error(f"Delete failed: {e}")
            else:
                st.warning("Enter a numeric Rule ID.")
    with colB:
        if st.button("Apply rules to existing 'Uncategorized' transactions"):
            try:
                tx_all = db.fetch_transactions()
                uncat = tx_all[tx_all["category"].eq("Uncategorized")]
                updated = apply_rules_to_df(uncat, db.list_rules())
                changed = updated[updated["category"].ne("Uncategorized")]
                id_to_cat = dict(zip(changed["id"], changed["category"]))
                db.update_categories(id_to_cat)
                st.success(f"Updated {len(id_to_cat)} transactions.")
            except Exception as e:
                st.error(f"Apply failed: {e}")

# ============ Tab 2: Transactions ============
with tab2:
    st.subheader("Transactions")

    months = db.distinct_months()
    selected_month = st.selectbox(
        "Filter by month",
        options=months or [month_str()],
        index=0,
        key="tx_month",
    )
    tx = db.fetch_transactions(month=selected_month)

    # Extra filters and search
    with st.expander("Filters", expanded=True):
        c1, c2, c3 = st.columns([2, 2, 2])
        with c1:
            search = st.text_input("Search description/merchant", placeholder="e.g., uber, grocery, rent")
        with c2:
            categories = sorted([c for c in tx["category"].fillna("Uncategorized").unique().tolist()])
            sel_cats = st.multiselect("Categories", categories, default=categories)
        with c3:
            accounts = sorted([a for a in tx["account"].fillna("").unique().tolist()])
            sel_accts = st.multiselect("Accounts", accounts, default=accounts)

    if not tx.empty:
        # Apply filters
        mask = pd.Series(True, index=tx.index)
        if search:
            t = (tx["description"].fillna("") + " " + tx["merchant"].fillna("")).str.lower()
            mask &= t.str.contains(search.lower(), na=False)
        if sel_cats:
            mask &= tx["category"].isin(sel_cats)
        if sel_accts:
            mask &= tx["account"].isin(sel_accts)
        tx_view = tx[mask].copy()

        # KPIs
        spend, income, net = monthly_kpis(tx_view)
        k1, k2, k3 = st.columns(3)
        k1.metric("Spend", currency(spend))
        k2.metric("Income", currency(income))
        k3.metric("Net", currency(net), delta=None)

        st.caption(f"{len(tx_view)} transactions in {selected_month} (filtered)")

        # Editor
        view_cols = ["id", "date", "description", "merchant", "amount", "account", "category"]
        editable = tx_view[view_cols].copy()

        edited = st.data_editor(
            editable,
            hide_index=True,
            column_config={
                "id": st.column_config.TextColumn("ID", disabled=True, width="small"),
                "date": st.column_config.TextColumn("Date", help="YYYY-MM-DD", width="small"),
                "description": st.column_config.TextColumn("Description", width="medium"),
                "merchant": st.column_config.TextColumn("Merchant", width="small"),
                "amount": st.column_config.NumberColumn("Amount", help="Negative=spend, Positive=income", format="$%.2f"),
                "account": st.column_config.TextColumn("Account", width="small"),
                "category": st.column_config.TextColumn("Category", help="Edit freely"),
            },
            use_container_width=True,
            height=480,
        )

        sb1, sb2 = st.columns([1, 1])
        with sb1:
            if st.button("Save category changes", type="primary"):
                merged = editable[["id", "category"]].merge(
                    edited[["id", "category"]],
                    on="id",
                    suffixes=("_old", "_new"),
                    how="inner",
                )
                changed = merged[merged["category_old"] != merged["category_new"]]
                id_to_cat = dict(zip(changed["id"], changed["category_new"]))
                n = db.update_categories(id_to_cat)
                st.success(f"Saved {n} updates.")
                st.rerun()
        with sb2:
            csv_data = tx_view.to_csv(index=False).encode("utf-8")
            st.download_button(
                "Download filtered CSV",
                data=csv_data,
                file_name=f"transactions_{selected_month}.csv",
                mime="text/csv",
            )
    else:
        st.info("No transactions yet. Upload some on the first tab.")

# ============ Tab 3: Dashboard & Budgets ============
with tab3:
    st.subheader("Dashboard & Budgets")

    months = db.distinct_months()
    m = st.selectbox("Month", options=months or [month_str()], index=0, key="dash_month")
    tx = db.fetch_transactions(month=m)

    if tx.empty:
        st.info("No data for this month yet.")
    else:
        # KPIs
        spend, income, net = monthly_kpis(tx)
        st.markdown("<div class='bb-subtitle'>This month</div>", unsafe_allow_html=True)
        c1, c2, c3 = st.columns(3)
        c1.metric("Income", currency(income))
        c2.metric("Spend", currency(spend))
        c3.metric("Net", currency(net), delta=None)

        # Aggregate spend by category (expenses positive for charts)
        cat_spend = (
            tx.assign(spend=spend_amount_series(tx))
            .groupby("category", as_index=False)["spend"]
            .sum()
            .sort_values("spend", ascending=False)
        )

        # Budgets
        budget_map = db.get_budget_map(m)
        cat_spend["budget"] = cat_spend["category"].map(budget_map).fillna(0.0)
        cat_spend["remaining"] = cat_spend["budget"] - cat_spend["spend"]

        # Charts
        ch1, ch2 = st.columns([1.2, 1])
        with ch1:
            fig = px.bar(
                cat_spend,
                x="category",
                y=["spend", "budget"],
                barmode="group",
                title=f"Spend vs Budget — {m}",
            )
            fig.update_layout(
                xaxis_title="", yaxis_title="Amount",
                legend_title="", margin=dict(t=60, l=10, r=10, b=10),
            )
            st.plotly_chart(fig, use_container_width=True)
        with ch2:
            pie = px.pie(
                cat_spend, names="category", values="spend", hole=0.5, title=f"Category breakdown — {m}"
            )
            pie.update_traces(textinfo="percent+label")
            st.plotly_chart(pie, use_container_width=True)

        st.divider()

        # Budget editor (inline)
        st.markdown("#### Budgets")
        b_edit = cat_spend[["category", "budget"]].rename(columns={"category": "Category", "budget": "Budget"})
        b_edited = st.data_editor(
            b_edit,
            hide_index=True,
            column_config={
                "Category": st.column_config.TextColumn("Category", disabled=True),
                "Budget": st.column_config.NumberColumn("Budget", format="$%.2f", step=25.0),
            },
            use_container_width=True,
            height=260,
        )
        if st.button("Save budgets", type="primary"):
            try:
                for _, r in b_edited.iterrows():
                    db.upsert_budget(r["Category"], m, float(r["Budget"] or 0.0))
                st.success("Budgets saved.")
                st.rerun()
            except Exception as e:
                st.error(f"Failed to save budgets: {e}")

        st.markdown("#### Budget progress")
        for _, row in cat_spend.iterrows():
            cat = row["category"]
            spend_amt = float(row["spend"])
            bud = float(row["budget"])
            rem = bud - spend_amt
            ratio = 0.0 if bud <= 0 else min(max(spend_amt / bud, 0.0), 1.0)

            pc1, pc2, pc3 = st.columns([3, 6, 3])
            with pc1:
                st.write(f"• {cat}")
            with pc2:
                st.progress(ratio, text=f"{currency(spend_amt)} / {currency(bud)}")
            with pc3:
                rem_txt = f"{currency(rem)} left" if rem >= 0 else f"Over by {currency(-rem)}"
                st.write(("✅ " if rem >= 0 else "⚠️ ") + rem_txt)

        st.divider()

        all_tx = db.fetch_transactions()
        if not all_tx.empty:
            df_trend = (
                all_tx.assign(month=all_tx["date"].str.slice(0, 7), spend=spend_amount_series(all_tx))
                .groupby("month", as_index=False)["spend"]
                .sum()
                .sort_values("month")
            )
            line = px.line(df_trend, x="month", y="spend", title="Monthly spend trend")
            line.update_layout(xaxis_title="", yaxis_title="Spend", margin=dict(t=60, l=10, r=10, b=10))
            st.plotly_chart(line, use_container_width=True)