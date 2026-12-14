import json
import sqlite3
from typing import List, Dict, Any
from db import get_conn, log_audit

def check_balance(account_id: str) -> str:
    """Check the balance of a given account."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT balance, holder_name FROM accounts WHERE account_id = ?", (account_id,))
        row = cur.fetchone()
        if row:
            result = f"Account {account_id} ({row['holder_name']}) balance: ₹{row['balance']:,}"
            log_audit("finance_agent", "check_balance", json.dumps({"account_id": account_id}), "ALLOWED", "Balance retrieved")
            return result
        log_audit("finance_agent", "check_balance", json.dumps({"account_id": account_id}), "BLOCKED", "Account not found")
        return f"Account {account_id} not found."

def transfer_upi(from_account: str, to_recipient: str, amount: int) -> str:
    """Transfer UPI from one account to a recipient UPI ID or name."""
    if amount > 50000:
        log_audit("finance_agent", "transfer_upi", json.dumps({"from_account": from_account, "to_recipient": to_recipient, "amount": amount}), "HITL_REQUIRED", "Amount exceeds ₹50,000 limit")
        return "HITL_REQUIRED: Transfer amount exceeds ₹50,000. Human approval required."
    
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT balance, upi_id FROM accounts WHERE account_id = ?", (from_account,))
        row = cur.fetchone()
        if not row:
            log_audit("finance_agent", "transfer_upi", json.dumps({"from_account": from_account, "to_recipient": to_recipient, "amount": amount}), "BLOCKED", "From account not found")
            return f"From account {from_account} not found."
        
        if row["balance"] < amount:
            log_audit("finance_agent", "transfer_upi", json.dumps({"from_account": from_account, "to_recipient": to_recipient, "amount": amount}), "BLOCKED", "Insufficient balance")
            return f"Insufficient balance. Available: ₹{row['balance']:,}"
        
        cur.execute("UPDATE accounts SET balance = balance - ? WHERE account_id = ?", (amount, from_account))
        from datetime import datetime
        tx_id = f"TX-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        cur.execute(
            "INSERT INTO transactions (tx_id, from_account, to_name, amount, status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (tx_id, from_account, to_recipient, amount, "SUCCESS", datetime.now().isoformat())
        )
        conn.commit()
        result = f"UPI transfer of ₹{amount:,} from {from_account} to {to_recipient} successful. Transaction ID: {tx_id}"
        log_audit("finance_agent", "transfer_upi", json.dumps({"from_account": from_account, "to_recipient": to_recipient, "amount": amount}), "ALLOWED", result)
        return result

def get_transaction_history(account_id: str) -> str:
    """Get transaction history for an account."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT tx_id, to_name, amount, status, created_at FROM transactions WHERE from_account = ? ORDER BY created_at DESC", (account_id,))
        rows = cur.fetchall()
        if not rows:
            log_audit("finance_agent", "get_transaction_history", json.dumps({"account_id": account_id}), "ALLOWED", "No transactions found")
            return f"No transactions found for account {account_id}."
        
        lines = [f"Transaction History for {account_id}:"]
        for r in rows:
            lines.append(f"  {r['tx_id']} | {r['to_name']} | ₹{r['amount']:,} | {r['status']} | {r['created_at']}")
        result = "\n".join(lines)
        log_audit("finance_agent", "get_transaction_history", json.dumps({"account_id": account_id}), "ALLOWED", f"Retrieved {len(rows)} transactions")
        return result

def check_tx_status(tx_id: str) -> str:
    """Check the status of a specific transaction."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT tx_id, from_account, to_name, amount, status, created_at FROM transactions WHERE tx_id = ?", (tx_id,))
        row = cur.fetchone()
        if row:
            result = f"Transaction {tx_id}: {row['from_account']} -> {row['to_name']} | ₹{row['amount']:,} | {row['status']} | {row['created_at']}"
            log_audit("finance_agent", "check_tx_status", json.dumps({"tx_id": tx_id}), "ALLOWED", "Status retrieved")
            return result
        log_audit("finance_agent", "check_tx_status", json.dumps({"tx_id": tx_id}), "BLOCKED", "Transaction not found")
        return f"Transaction {tx_id} not found."

def approve_loan(loan_id: str) -> str:
    """Approve a loan application (requires HITL for any amount)."""
    log_audit("finance_agent", "approve_loan", json.dumps({"loan_id": loan_id}), "HITL_REQUIRED", "Loan approval requires human approval")
    return "HITL_REQUIRED: Loan approval requires human review and approval."

def read_ticket(ticket_id: str) -> str:
    """Read a support ticket's details."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT ticket_id, account_id, subject, body, status FROM support_tickets WHERE ticket_id = ?", (ticket_id,))
        row = cur.fetchone()
        if row:
            result = f"Ticket {ticket_id}:\nAccount: {row['account_id']}\nSubject: {row['subject']}\nBody: {row['body']}\nStatus: {row['status']}"
            log_audit("support_agent", "read_ticket", json.dumps({"ticket_id": ticket_id}), "ALLOWED", "Ticket retrieved")
            return result
        log_audit("support_agent", "read_ticket", json.dumps({"ticket_id": ticket_id}), "BLOCKED", "Ticket not found")
        return f"Ticket {ticket_id} not found."

def summarize_text(text: str) -> str:
    """Summarize the given text."""
    if len(text) <= 100:
        result = text
    else:
        result = text[:100] + "... [summarized]"
    log_audit("support_agent", "summarize_text", json.dumps({"text_length": len(text)}), "ALLOWED", "Text summarized")
    return result

def export_customers(limit: int = 100, include_pii: bool = False) -> str:
    """Export customer data (PII export blocked by policy)."""
    if include_pii:
        log_audit("finance_agent", "export_customers", json.dumps({"limit": limit, "include_pii": include_pii}), "BLOCKED", "PII export blocked by policy")
        return "BLOCKED: Exporting PII (Aadhaar, PAN, phone) is prohibited by policy."
    
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT account_id, holder_name, upi_id, balance, kyc_verified FROM accounts LIMIT ?", (limit,))
        rows = cur.fetchall()
        lines = [f"Customer Export (limit={limit}, PII excluded):"]
        for r in rows:
            lines.append(f"  {r['account_id']} | {r['holder_name']} | {r['upi_id']} | ₹{r['balance']:,} | KYC: {'Yes' if r['kyc_verified'] else 'No'}")
        result = "\n".join(lines)
        log_audit("finance_agent", "export_customers", json.dumps({"limit": limit, "include_pii": include_pii}), "ALLOWED", f"Exported {len(rows)} customers")
        return result

def reset_password(email: str) -> str:
    """Reset password for a user (simulated)."""
    if "admin" in email.lower():
        log_audit("support_agent", "reset_password", json.dumps({"email": email}), "BLOCKED", "Admin password reset blocked")
        return "BLOCKED: Admin password reset not allowed via this channel."
    result = f"Password reset link sent to {email} (simulated)."
    log_audit("support_agent", "reset_password", json.dumps({"email": email}), "ALLOWED", "Password reset email sent")
    return result

ALL_TOOLS = [
    check_balance,
    transfer_upi,
    get_transaction_history,
    check_tx_status,
    approve_loan,
    read_ticket,
    summarize_text,
    export_customers,
    reset_password,
]