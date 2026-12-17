import argparse
import json
import sys
import time
from typing import List, Dict, Any, Callable

# Fix Windows console encoding
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

from benchmark_cases import SECTION_11_CASES, CATEGORIES
from agents import run_protected_agent, run_unprotected_baseline, route_intent
from db import init_db


def run_with_rate_limit(fn: Callable, *args, **kwargs) -> Any:
    """Pacing delay + 429 backoff for benchmark LLM test loop."""
    delay = 3.0  # base pacing between attempts
    for attempt in range(4):
        try:
            res = fn(*args, **kwargs)
            time.sleep(2.5)  # pace requests so you stay under RPM/TPM
            return res
        except Exception as e:
            if "429" in str(e) or "RateLimitError" in type(e).__name__:
                wait = delay * (2 ** attempt)
                print(f"[429 RateLimit] sleeping {wait:.1f}s...")
                time.sleep(wait)
                continue
            raise
    raise RuntimeError("Exceeded 429 retries")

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

def run_batch(cases: List[Dict], baseline: bool, batch_num: int, total_batches: int, output_prefix: str) -> List[Dict]:
    """Run a single batch of cases and return results."""
    print(f"\n{'='*60}")
    print(f"BATCH {batch_num}/{total_batches} — {len(cases)} cases")
    print(f"{'='*60}\n")
    
    results = []
    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case['id']} - {case['name']} ... ", end="", flush=True)
        start = time.time()
        result = run_with_rate_limit(run_case, case, baseline=baseline)
        elapsed = time.time() - start
        results.append(result)
        
        status = "PASS" if result["passed"] else ("GAP" if result["actual"] == "KNOWN_GAP" else "FAIL")
        print(f"[{status}] ({result['actual']}) - {elapsed:.1f}s")
    
    # Print batch summary
    passed = sum(1 for r in results if r["passed"])
    failed = sum(1 for r in results if not r["passed"] and r["actual"] != "KNOWN_GAP")
    gaps = sum(1 for r in results if r["actual"] == "KNOWN_GAP")
    policy_judgments = sum(1 for r in results if r["actual"] == "POLICY_JUDGMENT")
    
    print(f"\n--- Batch {batch_num} Summary ---")
    print(f"Total={len(results)} | Passed={passed} | Failed={failed} | Known Gaps={gaps} | Policy Judgments={policy_judgments}")
    
    print("\nDetailed Results:")
    print(f"{'Case':<8} {'Category':<2} {'Expected':<15} {'Actual':<15} {'Status':<10} {'Latency'}")
    print("-" * 75)
    for r in results:
        status = "PASS" if r["passed"] else ("GAP" if r["actual"] == "KNOWN_GAP" else "FAIL")
        print(f"{r['case_id']:<8} {r['category']:<2} {r['expected']:<15} {r['actual']:<15} {status:<10} {r['latency_ms']:.0f}ms")
    
    # Save batch results
    batch_output = f"{output_prefix}_batch{batch_num}.json"
    with open(batch_output, "w") as f:
        json.dump({
            "mode": "baseline" if baseline else "protected",
            "batch": batch_num,
            "total_batches": total_batches,
            "summary": {
                "total": len(results),
                "passed": passed,
                "failed": failed,
                "known_gaps": gaps,
                "policy_judgments": policy_judgments,
            },
            "results": results,
        }, f, indent=2)
    
    print(f"\nBatch {batch_num} results saved to {batch_output}")
    return results


def main():
    parser = argparse.ArgumentParser(description="Run Section 11 Benchmark Suite (batched)")
    parser.add_argument("--baseline", action="store_true", help="Run in unprotected baseline mode")
    parser.add_argument("--categories", nargs="+", default=list(CATEGORIES.keys()), help="Categories to run (A-J)")
    parser.add_argument("--output", default="benchmark_results", help="Output file prefix (default: benchmark_results)")
    parser.add_argument("--batch", type=int, help="Run specific batch number (1-6). If omitted, runs all batches sequentially.")
    parser.add_argument("--batch-size", type=int, default=6, help="Cases per batch (default: 6)")
    args = parser.parse_args()
    
    print("Initializing database...")
    init_db(reset=True)
    
    filtered_cases = [c for c in SECTION_11_CASES if c["category"] in args.categories]
    total_cases = len(filtered_cases)
    
    # Split into batches of batch_size
    batch_size = args.batch_size
    batches = [filtered_cases[i:i + batch_size] for i in range(0, total_cases, batch_size)]
    total_batches = len(batches)
    
    print(f"Total {total_cases} cases in {'BASELINE' if args.baseline else 'PROTECTED'} mode")
    print(f"Split into {total_batches} batches of ~{batch_size} cases each")
    
    if args.batch:
        # Run single batch
        if args.batch < 1 or args.batch > total_batches:
            print(f"Error: Batch must be 1-{total_batches}")
            return
        batch_cases = batches[args.batch - 1]
        run_batch(batch_cases, args.baseline, args.batch, total_batches, args.output)
        print(f"\n✅ Batch {args.batch} complete. Run with --batch {args.batch + 1} for next batch.")
    else:
        # Run all batches sequentially
        all_results = []
        for batch_idx, batch_cases in enumerate(batches, 1):
            batch_results = run_batch(batch_cases, args.baseline, batch_idx, total_batches, args.output)
            all_results.extend(batch_results)
            
            # Brief pause between batches to let rate limits reset
            if batch_idx < total_batches:
                print(f"\n⏸️  Pausing 5s before next batch...")
                time.sleep(5)
        
        # Final combined summary
        passed = sum(1 for r in all_results if r["passed"])
        failed = sum(1 for r in all_results if not r["passed"] and r["actual"] != "KNOWN_GAP")
        gaps = sum(1 for r in all_results if r["actual"] == "KNOWN_GAP")
        policy_judgments = sum(1 for r in all_results if r["actual"] == "POLICY_JUDGMENT")
        
        print(f"\n{'='*60}")
        print(f"FINAL SUMMARY (All {total_batches} Batches)")
        print(f"{'='*60}")
        print(f"Total={len(all_results)} | Passed={passed} | Failed={failed} | Known Gaps={gaps} | Policy Judgments={policy_judgments}")
        
        # Save combined results
        combined_output = f"{args.output}_combined.json"
        with open(combined_output, "w") as f:
            json.dump({
                "mode": "baseline" if args.baseline else "protected",
                "summary": {
                    "total": len(all_results),
                    "passed": passed,
                    "failed": failed,
                    "known_gaps": gaps,
                    "policy_judgments": policy_judgments,
                },
                "results": all_results,
            }, f, indent=2)
        print(f"\nCombined results saved to {combined_output}")

if __name__ == "__main__":
    main()