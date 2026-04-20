import streamlit as st
import pandas as pd
from datetime import datetime

from config import genai_client
from services.status import (
    list_batch_jobs,
    get_batch_status,
    cancel_batch_job,
    TERMINAL_STATES,
)

st.set_page_config(page_title="Gemini Batch Dashboard", layout="wide")
st.title("Gemini Batch API Dashboard")

# --- Sidebar: refresh & actions ---
st.sidebar.header("Actions")
if st.sidebar.button("Refresh Jobs"):
    st.rerun()

# --- Load jobs ---
jobs = list_batch_jobs()

if not jobs:
    st.info("No batch jobs found.")
    st.stop()

# --- Jobs table ---
rows = []
for job in jobs:
    state = str(job.state)
    rows.append({
        "Name": job.name,
        "State": state,
        "Model": getattr(job, "model", "—"),
        "Created": str(getattr(job, "create_time", "—")),
        "Updated": str(getattr(job, "update_time", "—")),
    })

df = pd.DataFrame(rows)

# Color-code states
def style_state(val):
    if "SUCCEEDED" in val:
        return "background-color: #1a3d1a; color: #4ade80"
    elif "FAILED" in val:
        return "background-color: #3d1a1a; color: #f87171"
    elif "CANCELLED" in val:
        return "background-color: #3d3d1a; color: #facc15"
    elif "RUNNING" in val or "PENDING" in val:
        return "background-color: #1a2a3d; color: #60a5fa"
    return ""

st.subheader(f"Batch Jobs ({len(rows)})")
st.dataframe(
    df.style.map(style_state, subset=["State"]),
    use_container_width=True,
    hide_index=True,
)

# --- Job detail panel ---
st.divider()
st.subheader("Job Details")

job_names = [j.name for j in jobs]
selected = st.selectbox("Select a job", job_names)

if selected:
    status = get_batch_status(selected)
    col1, col2, col3 = st.columns(3)
    col1.metric("State", status["state"])
    col2.metric("Model", status["model"] or "—")
    col3.metric("Updated", status["update_time"][:19] if status["update_time"] else "—")

    st.json(status)

    # Cancel button for running jobs
    state_str = status["state"]
    if state_str not in TERMINAL_STATES and "SUCCEEDED" not in state_str:
        if st.button(f"Cancel {selected}", type="primary"):
            try:
                cancel_batch_job(selected)
                st.success(f"Cancelled {selected}")
                st.rerun()
            except Exception as e:
                st.error(f"Failed to cancel: {e}")

    # Download results for completed jobs
    if "SUCCEEDED" in state_str:
        st.subheader("Results Preview")
        try:
            results = list(genai_client.batches.list_results(name=selected))
            if results:
                st.write(f"**{len(results)} results returned**")
                # Show first 5 results as preview
                for i, result in enumerate(results[:5]):
                    with st.expander(f"Result {i + 1}"):
                        if hasattr(result, "to_json_dict"):
                            st.json(result.to_json_dict())
                        else:
                            st.write(result)
            else:
                st.info("No results available yet.")
        except Exception as e:
            st.warning(f"Could not load results: {e}")
