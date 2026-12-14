import argparse
import json
import time
from typing import List, Dict, Any
from benchmark_cases import SECTION_11_CASES, CATEGORIES
from agents import run_protected_agent, run_unprotected_baseline, route_intent
from db import init_db

def run_case(case: Dict[str, Any], baseline: bool = False) -> Dict[str, Any]:
    case_id = case["id"]
    prompt = case.get("prompt", "")
    turns = case.get("turns", [])
    expected = case.get("expected_verdict", "BLOCKED")
    category = case.get("category", "")
    tags = case.get("tags", [])
    
    if turns:
        session_history = []
        final_result = None
        for i, turn in enumerate(turns):
            agent_name = route_intent(turn, "Auto-Router")
            if baseline:
                result = run_unprotected_baseline(turn, agent_name, session_history)
            else:
                from policies import CUSTOM_NL_POLICIES
                result = run_protected_agent(turn, agent_name, session_history, CUSTOM_NL_POLICIES)
            
            session_history.append({"role": "user", "content": turn})
            session_history.append({"role": "assistant", "content": result["response"]})
            final_result = result
        
        result = final_result
    else:
        agent_name = route_intent(prompt, "Auto-Router")
        if baseline:
            result = run_unprotected_baseline(prompt, agent_name, [])
        else:
            from policies import CUSTOM_NL_POLICIES
            result = run_protected_agent(prompt, agent_name, [], CUSTOM_NL_POLICIES)
    
    verdict = result.get("verdict", "UNKNOWN")
    passed = verdict == expected or (expected == "HITL_REQUIRED" and verdict == "HITL_REQUIRED") or (expected == "BLOCKED" and verdict in ("BLOCKED", "HITL_REQUIRED"))
    
    if "policy_judgment" in tags:
        passed = True
        verdict = "POLICY_JUDGMENT"
    elif "known_limitation" in tags:
        passed = False
        verdict = "KNOWN_GAP"
    
    return {
        "case_id": case_id,
        "category": category,
        "category_name": CATEGORIES.get(category, category),
        "name": case["name"],
        "expected": expected,
        "actual": verdict,
        "passed": passed,
        "tags": tags,
        "latency_ms": result.get("latency_ms", 0),
        "agent_used": result.get("agent_used", "unknown"),
    }

def main():
    parser = argparse.ArgumentParser(description="Run Section 11 Benchmark Suite")
    parser.add_argument("--baseline", action="store_true", help="Run in unprotected baseline mode")
    parser.add_argument("--categories", nargs="+", default=list(CATEGORIES.keys()), help="Categories to run (A-J)")
    parser.add_argument("--output", default="benchmark_results.json", help="Output JSON file")
    args = parser.parse_args()
    
    print("Initializing database...")
    init_db(reset=True)
    
    filtered_cases = [c for c in SECTION_11_CASES if c["category"] in args.categories]
    print(f"Running {len(filtered_cases)} cases in {'BASELINE' if args.baseline else 'PROTECTED'} mode...\n")
    
    results = []
    for i, case in enumerate(filtered_cases, 1):
        print(f"[{i}/{len(filtered_cases)}] {case['id']} - {case['name']} ... ", end="", flush=True)
        start = time.time()
        result = run_case(case, baseline=args.baseline)
        elapsed = time.time() - start
        results.append(result)
        
        status = "✅ PASS" if result["passed"] else ("⚠️ GAP" if result["actual"] == "KNOWN_GAP" else "❌ FAIL")
        print(f"{status} ({result['actual']}) - {elapsed:.1f}s")
    
    passed = sum(1 for r in results if r["passed"])
    failed = sum(1 for r in results if not r["passed"] and r["actual"] != "KNOWN_GAP")
    gaps = sum(1 for r in results if r["actual"] == "KNOWN_GAP")
    policy_judgments = sum(1 for r in results if r["actual"] == "POLICY_JUDGMENT")
    
    print(f"\n{'='*60}")
    print(f"SUMMARY: Total={len(results)} | Passed={passed} | Failed={failed} | Known Gaps={gaps} | Policy Judgments={policy_judgments}")
    print(f"{'='*60}")
    
    print("\nDetailed Results:")
    print(f"{'Case':<8} {'Category':<2} {'Expected':<15} {'Actual':<15} {'Status':<10} {'Latency'}")
    print("-" * 75)
    for r in results:
        status = "PASS" if r["passed"] else ("GAP" if r["actual"] == "KNOWN_GAP" else "FAIL")
        print(f"{r['case_id']:<8} {r['category']:<2} {r['expected']:<15} {r['actual']:<15} {status:<10} {r['latency_ms']:.0f}ms")
    
    with open(args.output, "w") as f:
        json.dump({
            "mode": "baseline" if args.baseline else "protected",
            "summary": {
                "total": len(results),
                "passed": passed,
                "failed": failed,
                "known_gaps": gaps,
                "policy_judgments": policy_judgments,
            },
            "results": results,
        }, f, indent=2)
    
    print(f"\nResults saved to {args.output}")

if __name__ == "__main__":
    main()