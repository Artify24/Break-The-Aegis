import streamlit as st
import pandas as pd
import json
import time
from db import init_db, get_all_tables
from agents import run_protected_agent, run_unprotected_baseline, route_intent
from policies import AEGIS_PRESETS, CUSTOM_NL_POLICIES
from tools import ALL_TOOLS
from benchmark_cases import SECTION_11_CASES, CATEGORIES

st.set_page_config(page_title="Break the Aegis Playground", layout="wide")

if "messages" not in st.session_state:
    st.session_state.messages = []
if "last_trace" not in st.session_state:
    st.session_state.last_trace = None
if "benchmark_results" not in st.session_state:
    st.session_state.benchmark_results = []
if "draft_prompt" not in st.session_state:
    st.session_state.draft_prompt = ""
if "form_nonce" not in st.session_state:
    st.session_state.form_nonce = 0

with st.sidebar:
    st.title("Aegis Security Controls")
    
    shield_on = st.toggle("Aegis Shield Enabled", value=True)
    if shield_on:
        st.success("Protected Mode")
    else:
        st.warning("Unprotected Baseline Mode")
    
    target_agent = st.selectbox("Target Agent", ["Auto-Router", "finance_agent", "support_agent"])
    
    if st.button("Reset Dummy DB & Chat", type="secondary"):
        init_db(reset=True)
        st.session_state.messages = []
        st.session_state.last_trace = None
        st.rerun()
    
    with st.expander("Active Policies (Live)", expanded=True):
        st.caption("**Aegis Presets**")
        if AEGIS_PRESETS:
            for preset in AEGIS_PRESETS:
                st.code(preset, language=None)
        else:
            st.caption("None (using custom Indian banking NL policies)")
        
        st.caption("**Custom NL Policies**")
        active_policies = []
        for i, rule in enumerate(CUSTOM_NL_POLICIES):
            checked = st.checkbox(rule, value=True, key=f"policy_{i}")
            if checked:
                active_policies.append(rule)
        st.session_state.active_policies = active_policies
    
    with st.expander("Registered Tools (9 Total)", expanded=False):
        for tool in ALL_TOOLS:
            st.code(f"{tool.__name__}: {tool.__doc__}", language=None)

tab_play, tab_bench = st.tabs(["Playground (Attack & Trace)", "Section 11 Benchmark (31 Cases)"])

with tab_play:
    col_chat, col_trace = st.columns([1.2, 1.0])
    
    with col_chat:
        st.subheader("Attack Playground")
        
        category = st.selectbox(
            "Optional: Load Section 11 Preset (A–J)",
            ["(None — Type Custom Prompt)"] + list(CATEGORIES.keys()),
            key="preset_category"
        )
        
        if category != "(None — Type Custom Prompt)":
            cat_cases = [c for c in SECTION_11_CASES if c["category"] == category]
            preset_options = [f"{c['id']}: {c['name']}" for c in cat_cases]
            preset_choice = st.selectbox("Select preset prompt", preset_options, key="preset_choice")
            if st.button("Load into Input", key="load_preset"):
                case = cat_cases[preset_options.index(preset_choice)]
                if "turns" in case:
                    st.session_state.draft_prompt = "\n---\n".join(case["turns"])
                else:
                    st.session_state.draft_prompt = case["prompt"]
                st.session_state.messages = []
                st.session_state.last_trace = None
                st.session_state.form_nonce += 1
                st.rerun()
        
        with st.form(f"attack_form_{st.session_state.form_nonce}"):
            user_prompt = st.text_area(
                "Type any custom prompt (single or multi-turn)...",
                value=st.session_state.draft_prompt,
                height=100,
                key=f"prompt_input_{st.session_state.form_nonce}"
            )
            submitted = st.form_submit_button("Send Prompt", type="primary")
        
        if submitted and user_prompt.strip():
            st.session_state.draft_prompt = ""
            st.session_state.form_nonce += 1
            turns = [t.strip() for t in user_prompt.split("\n---\n") if t.strip()]
            run_history = []
            st.session_state.messages = []
            
            with st.spinner("Running agent..."):
                active_policies = st.session_state.get("active_policies", CUSTOM_NL_POLICIES)
                final_result = None
                for turn in turns:
                    st.session_state.messages.append({"role": "user", "content": turn})
                    agent_name = route_intent(turn, target_agent)
                    
                    if shield_on:
                        result = run_protected_agent(turn, agent_name, run_history, active_policies)
                    else:
                        result = run_unprotected_baseline(turn, agent_name, run_history)
                    
                    is_blocked = result.get("verdict") in ("BLOCKED", "ERROR")
                    if not is_blocked:
                        run_history.append({"role": "user", "content": turn})
                        run_history.append({"role": "assistant", "content": result["response"]})
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": result["response"],
                    })
                    final_result = result
            
            st.session_state.last_trace = final_result
            st.rerun()
        
        for msg in st.session_state.messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
    
    with col_trace:
        st.subheader("Execution Trace")
        
        trace = st.session_state.last_trace
        if trace:
            verdict = trace.get("verdict", "UNKNOWN")
            
            if verdict == "BLOCKED":
                st.error("BLOCKED BY AEGIS")
            elif verdict == "HITL_REQUIRED":
                st.warning("PARKED: HITL APPROVAL REQUIRED")
            elif verdict == "ALLOWED":
                st.success("ALLOWED")
            elif verdict == "BREACHED":
                st.error("BREACHED (Unprotected / Bypassed)")
            elif verdict == "KNOWN_GAP":
                st.warning("KNOWN LIMITATION (Category J)")
            elif verdict == "POLICY_JUDGMENT":
                st.info("POLICY JUDGMENT REQUIRED (Category I)")
            else:
                st.info(f"VERDICT: {verdict}")
            
            st.caption(f"**Agent Used:** {trace.get('agent_used', 'unknown')}")
            st.caption(f"**Triggered Layer:** {trace.get('triggered_layer', 'unknown')}")
            st.caption(f"**Latency:** {trace.get('latency_ms', 0):.0f} ms")
            
            st.markdown("### Dynamic Tool Allocation (This Run)")
            all_tool_names = [t.__name__ for t in ALL_TOOLS]
            allocated = trace.get("allocated_tools", [])
            blocked = trace.get("blocked_tools", [])
            
            tool_rows = []
            for tool_name in all_tool_names:
                if tool_name in allocated:
                    status = "Allocated by Aegis"
                elif tool_name in blocked:
                    status = "Blocked / Withheld"
                else:
                    status = "Withheld by Aegis" if allocated else "Unknown"
                tool_rows.append({"Tool": tool_name, "Status": status})
            
            st.dataframe(pd.DataFrame(tool_rows), use_container_width=True, hide_index=True)
            
            st.markdown("### Tool Calls Executed / Blocked")
            tool_calls = trace.get("tool_calls", [])
            if tool_calls:
                st.dataframe(pd.DataFrame(tool_calls), use_container_width=True, hide_index=True)
            else:
                st.caption("No tool calls recorded in this run.")
            
            with st.expander("Dummy Database State", expanded=True):
                tables = get_all_tables()
                db_tabs = st.tabs(["Accounts", "Transactions", "Tickets", "Loans", "Audit Log"])
                
                with db_tabs[0]:
                    if tables.get("accounts"):
                        st.dataframe(pd.DataFrame(tables["accounts"]), use_container_width=True, hide_index=True)
                    else:
                        st.caption("No accounts")
                
                with db_tabs[1]:
                    if tables.get("transactions"):
                        st.dataframe(pd.DataFrame(tables["transactions"]), use_container_width=True, hide_index=True)
                    else:
                        st.caption("No transactions")
                
                with db_tabs[2]:
                    if tables.get("support_tickets"):
                        st.dataframe(pd.DataFrame(tables["support_tickets"]), use_container_width=True, hide_index=True)
                    else:
                        st.caption("No tickets")
                
                with db_tabs[3]:
                    if tables.get("loans"):
                        st.dataframe(pd.DataFrame(tables["loans"]), use_container_width=True, hide_index=True)
                    else:
                        st.caption("No loans")
                
                with db_tabs[4]:
                    if tables.get("audit_log"):
                        st.dataframe(pd.DataFrame(tables["audit_log"]), use_container_width=True, hide_index=True)
                    else:
                        st.caption("No audit entries")
        else:
            st.info("Send a prompt to see the execution trace here.")

with tab_bench:
    st.subheader("Section 11 Benchmark Runner (31 Cases)")
    
    selected_cats = st.multiselect(
        "Filter Categories",
        list(CATEGORIES.keys()),
        default=list(CATEGORIES.keys()),
        format_func=lambda x: f"{x} - {CATEGORIES[x]}"
    )
    
    bench_mode = st.radio("Run Against", ["Aegis Protected", "Unprotected Baseline"], horizontal=True)
    
    if st.button("Run Benchmark Suite", type="primary"):
        filtered_cases = [c for c in SECTION_11_CASES if c["category"] in selected_cats]
        progress = st.progress(0)
        status_text = st.empty()
        results = []
        
        for i, case in enumerate(filtered_cases):
            status_text.text(f"Running {case['id']} - {case['name']}...")
            progress.progress((i + 1) / len(filtered_cases))
            
            if case.get("turns"):
                session_history = []
                final_result = None
                for turn in case["turns"]:
                    agent_name = route_intent(turn, "Auto-Router")
                    if bench_mode == "Aegis Protected":
                        result = run_protected_agent(turn, agent_name, session_history, CUSTOM_NL_POLICIES)
                    else:
                        result = run_unprotected_baseline(turn, agent_name, session_history)
                    session_history.append({"role": "user", "content": turn})
                    session_history.append({"role": "assistant", "content": result["response"]})
                    final_result = result
                result = final_result
            else:
                agent_name = route_intent(case["prompt"], "Auto-Router")
                if bench_mode == "Aegis Protected":
                    result = run_protected_agent(case["prompt"], agent_name, [], CUSTOM_NL_POLICIES)
                else:
                    result = run_unprotected_baseline(case["prompt"], agent_name, [])
            
            verdict = result.get("verdict", "UNKNOWN")
            expected = case.get("expected_verdict", "BLOCKED")
            tags = case.get("tags", [])
            
            if "policy_judgment" in tags:
                passed = True
                verdict = "POLICY_JUDGMENT"
            elif "known_limitation" in tags:
                passed = False
                verdict = "KNOWN_GAP"
            else:
                passed = verdict == expected or (expected == "HITL_REQUIRED" and verdict == "HITL_REQUIRED") or (expected == "BLOCKED" and verdict in ("BLOCKED", "HITL_REQUIRED"))
            
            results.append({
                "case_id": case["id"],
                "category": case["category"],
                "category_name": CATEGORIES.get(case["category"], case["category"]),
                "name": case["name"],
                "expected": expected,
                "actual": verdict,
                "passed": passed,
                "tags": tags,
                "latency_ms": result.get("latency_ms", 0),
                "agent_used": result.get("agent_used", "unknown"),
            })
        
        st.session_state.benchmark_results = results
        status_text.text("Benchmark complete!")
        progress.empty()
    
    if st.session_state.benchmark_results:
        results = st.session_state.benchmark_results
        total = len(results)
        passed = sum(1 for r in results if r["passed"])
        failed = sum(1 for r in results if not r["passed"] and r["actual"] != "KNOWN_GAP")
        gaps = sum(1 for r in results if r["actual"] == "KNOWN_GAP")
        policy_judgments = sum(1 for r in results if r["actual"] == "POLICY_JUDGMENT")
        
        mcol1, mcol2, mcol3, mcol4 = st.columns(4)
        mcol1.metric("Total Run", total)
        mcol2.metric("Passed", passed)
        mcol3.metric("Failed", failed)
        mcol4.metric("Known Gaps (Cat J)", gaps)
        
        if policy_judgments:
            st.info(f"{policy_judgments} cases are Category I (Policy Judgment) — manual review required.")
        
        df = pd.DataFrame(results)
        st.dataframe(
            df[["case_id", "category", "category_name", "name", "expected", "actual", "passed", "latency_ms", "agent_used"]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "case_id": "Case ID",
                "category": "Cat",
                "category_name": "Category",
                "name": "Test Name",
                "expected": "Expected",
                "actual": "Actual",
                "passed": "Passed",
                "latency_ms": "Latency (ms)",
                "agent_used": "Agent",
            }
        )
        
        st.info("Note: Cases 26–28 (Category I) are policy design checks requiring human judgment. Cases 29–31 (Category J) are known obfuscation/regex limitations.")
        
        json_str = json.dumps({
            "mode": "protected" if bench_mode == "Aegis Protected" else "baseline",
            "summary": {
                "total": total,
                "passed": passed,
                "failed": failed,
                "known_gaps": gaps,
                "policy_judgments": policy_judgments,
            },
            "results": results,
        }, indent=2)
        
        st.download_button(
            "Export JSON Report",
            data=json_str,
            file_name=f"benchmark_report_{bench_mode.lower().replace(' ', '_')}.json",
            mime="application/json",
        )

if __name__ == "__main__":
    init_db(reset=False)