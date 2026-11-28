import os
from html import escape
from pathlib import Path

import streamlit as st

from classifier import classifier_from_env
from helpdesk import Helpdesk
from storage import OUTCOMES, Store

ROOT = Path(__file__).resolve().parent


@st.cache_resource
def workspace():
    classifier = classifier_from_env()
    path = os.environ.get("HELPDESK_DB_PATH") or ROOT / "runtime" / "helpdesk.sqlite3"
    return Helpdesk(Store(path), classifier)


def show_chat(desk, user_id, simulate_timeout):
    st.subheader("Employee chat")
    st.caption(f"{user_id} · {desk.directory[user_id]}")
    for decision in desk.store.list_decisions(user_id):
        show_turn(decision)
    if message := st.chat_input("Describe your IT issue", max_chars=2000):
        try:
            with st.spinner("Reviewing your issue…"):
                decision = desk.decide(user_id, message, timeout_after_create=simulate_timeout)
        except ValueError as error:
            st.error(str(error))
        else:
            show_turn(decision)


def show_turn(decision):
    with st.chat_message("user"):
        st.text(decision["message"])
    with st.chat_message("assistant"):
        st.markdown(decision["response"])
        st.caption(f"{decision['outcome']} · {decision['category']} · {decision['priority']}")


def show_dashboard(desk, reviewer):
    st.subheader("Decision dashboard")
    decisions = desk.store.list_decisions()
    if not decisions:
        st.info("Send a message in Employee chat to see the decision here.")
        return

    rows = []
    for original in reversed(decisions):
        history = desk.store.list_overrides(original["request_id"])
        effective = {**original}
        for entry in history:
            effective.update(entry["changes"])
        rows.append((original, effective, history))

    metrics = st.columns(4)
    metrics[0].metric("Conversations", len(rows))
    metrics[1].metric("Answered", sum(row["outcome"] == "Answered" for _, row, _ in rows))
    metrics[2].metric("Tickets raised", sum(row["outcome"] == "Ticket raised" for _, row, _ in rows))
    metrics[3].metric(
        "Refusals", sum(row["outcome"] == "Refused" or bool(row.get("partial_refusal")) for _, row, _ in rows)
    )
    filter_columns = st.columns(2)
    outcome = filter_columns[0].selectbox("Outcome filter", ("All outcomes", *OUTCOMES))
    category = filter_columns[1].selectbox("Category filter", ("All categories", *desk.categories))
    visible = [
        (original, row, history) for original, row, history in rows
        if (outcome == "All outcomes" or row["outcome"] == outcome)
        and (category == "All categories" or row["category"] == category)
    ]
    if not visible:
        st.info("No conversations match these filters.")
        return
    show_decision_table(visible)

    by_id = {row["request_id"]: (original, row, history) for original, row, history in visible}
    selected = st.selectbox(
        "Review a conversation",
        list(by_id),
        format_func=lambda key: (
            f"{by_id[key][1]['user_id']} · {by_id[key][1]['category']} · {key[:8]}"
        ),
    )
    original, effective, history = by_id[selected]
    with st.container(border=True):
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Employee message**")
            st.text(original["message"])
            if original["redactions"]:
                st.caption("Masked fields · " + ", ".join(original["redactions"]))
        with col2:
            st.markdown("**Assistant response**")
            st.markdown(original["response"])
        st.caption(
            f"Original decision · {original['outcome']} · {original['reason'].replace('_', ' ')}"
            f" · {original['source']}"
        )
        if original.get("ticket_status"):
            st.caption(original["ticket_status"])
        if "retrieval_score" in original:
            st.caption(f"Retrieval score · {original['retrieval_score']}")
        if original.get("blocked_article"):
            st.caption(f"Withheld article · {original['blocked_article']}")
        if original.get("suggestion"):
            suggestion = original["suggestion"]
            st.caption(
                f"Classifier suggestion · {suggestion['category']} · "
                f"{suggestion['urgency']} · {suggestion['intent'].replace('_', ' ')}"
            )

    with st.expander("Override and audit history"):
        for entry in history:
            changes = ", ".join(f"{field} → {value}" for field, value in entry["changes"].items())
            st.text(f"{entry['created_at']} · {entry['reviewer']} · {changes}")
            st.text(entry["reason"])
        with st.form(f"override-{selected}"):
            fields = st.columns(3)
            category = fields[0].selectbox(
                "Category", desk.categories, index=desk.categories.index(effective["category"])
            )
            priority = fields[1].selectbox(
                "Priority", desk.priorities, index=desk.priorities.index(effective["priority"])
            )
            outcome = fields[2].selectbox(
                "Outcome", OUTCOMES, index=OUTCOMES.index(effective["outcome"])
            )
            reason = st.text_input("Reason for change", max_chars=500)
            submitted = st.form_submit_button("Save override")
        if submitted:
            values = {"category": category, "priority": priority, "outcome": outcome}
            changes = {key: value for key, value in values.items() if value != effective[key]}
            try:
                desk.override(selected, reviewer, changes, reason)
            except ValueError as error:
                st.error(str(error))
            else:
                st.rerun()


def show_decision_table(rows):
    headers = ("Employee", "Outcome", "Category", "Priority", "Scope", "Evidence", "Reason", "Decision source")
    heading = "".join(f'<th scope="col" style="text-align:left">{label}</th>' for label in headers)
    body = []
    for _, row, _ in rows:
        evidence = " · ".join(filter(None, (row.get("article"), row.get("ticket"))))
        values = (
            row["user_id"], row["outcome"], row["category"], row["priority"], row["scope"],
            evidence or "—", row["reason"].replace("_", " "), row["source"],
        )
        body.append("<tr>" + "".join(f"<td>{escape(value)}</td>" for value in values) + "</tr>")
    st.html(
        '<div style="overflow-x:auto">'
        '<table aria-label="Conversation decisions" style="width:100%;min-width:760px">'
        f"<thead><tr>{heading}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def main():
    st.set_page_config(page_title="IT Helpdesk", page_icon="💬", layout="wide")
    desk = workspace()
    st.title("IT Helpdesk")
    view = st.segmented_control(
        "Workspace view", ["Employee chat", "Lead dashboard"],
        default="Employee chat", label_visibility="collapsed",
    )
    with st.sidebar:
        st.header("Demo context")
        user_id = st.selectbox("Employee", list(desk.directory))
        st.caption(desk.directory[user_id])
        simulate_timeout = st.toggle(
            "Simulate ticket timeout", help="A new mock ticket is saved before the timeout."
        )
        st.caption("Mock directory and ticket system")
        if view == "Lead dashboard":
            reviewer = st.selectbox("Reviewer", list(desk.directory), index=3)
    if view == "Lead dashboard":
        show_dashboard(desk, reviewer)
    else:
        show_chat(desk, user_id, simulate_timeout)


main()
