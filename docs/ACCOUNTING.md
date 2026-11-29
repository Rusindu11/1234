# Accounting contract

## Transaction boundaries

`users` is the serialization root for a user's financial mutations. Order creation, admission, settlement, refund, admin adjustment and expiry take a PostgreSQL row lock before changing that user's balance. Unique request/order keys plus payload fingerprints distinguish retries from a different request using the same key. Business checks and all dependent records are inside the same transaction. Provider HTTP calls are **outside** DB transactions; there is no claim of a distributed ACID transaction with an external processor.

- **Credits are lots, not currency.** Welcome, limited guest, bonus, promotional, purchased and subscription lots have start/expiry dates and original, remaining and held values. Constraints enforce `0 ≤ held ≤ remaining ≤ original`. Available balance is derived from currently valid `remaining − held`; it is never a client-supplied number. The expiry worker emits adjustments for unused units; an in-flight reservation may still settle.
- **AI admission:** validate account/plan/model and daily/concurrent limits, snapshot eligible routes, reserve earliest-expiring units, create job/thread/user message together. An insufficient balance rolls everything back. One active turn per conversation preserves message order.
- **Success policy:** only nonempty accepted provider output saved in the same transaction as the assistant message and terminal job counts as success. Consume held units, append the credit movement and per-lot attribution atomically. On failure/lease expiry release holds. Record a provider attempt *before* crossing the network so crashes leave a cost-reconciliation trail. Attempts may have unknown vendor costs. No automatic resubmission of a lost media request.
- **Payment confirmation:** signed callback and order snapshot agree; lock owner then order; serialize provider reference; post income, create term and lot, append movement and notice, set paid. A second success callback creates none of these again. Late frontend redirects cannot activate anything. Multiple separately authorized purchases are distinct orders, not duplicates.
- **Refund:** reserve the entire unused paid lot before external refund submission. Verified full reversal posts a new contra journal, revokes the paid term and retires remaining credits. Chargebacks can arrive after use; preserve spent history, clear outstanding holds, never drive balances below zero, and suspend the disputed account. Reconcile discrepancies with the merchant rather than editing posted rows.

## Ledger and reports

A journal row contains **one debit, one distinct credit, one positive integer amount in minor units, and one currency**. The `ledger_lines` view expands it into two equal-and-opposite signed postings. An unbalanced journal is unrepresentable. `event_key` is unique. Database update/delete triggers protect the journal, credit event log, and admin audit; the production runtime role also cannot truncate them. A trusted DB owner can still administer the database: use restricted credentials, off-site backups and external audit retention, not claims of tamper-proof hardware.

| Event | Debit | Credit |
|---|---|---|
| Verified package/term | Gateway receivable | Income: credit purchases / monthly / yearly |
| Full refund/chargeback | Contra: refunds | Gateway receivable |
| Operating expense | Expense category | Cash or accounts payable |
| Actual AI cost from invoice | Expense: AI provider | Accounts payable |
| Pay a posted invoice | Accounts payable | Cash |
| Other recorded income | Cash | Income: other |

Money is never added across currencies. The dashboard is a **management P&L based on verified receipts and incurred costs, including posted payables**, not an audited statutory revenue-recognition system. Gross sales minus refunds = net revenue; gross profit subtracts direct AI/GPU/gateway costs, net profit subtracts all posted expenses. Margin is undefined at zero revenue. Requests estimate attribution of *already purchased* credits; they are not a second income stream. Free credits have zero attributed revenue. Unconfirmed estimates are not ledger expenses. Invoice reconciliation records actual cost exactly once per attempt. Package-level contribution allocates available same-currency provider cost by consumed credit share; it is an estimate, not a new booking. Do not enter the same provider charge as both a manual expense and a usage reconciliation. Multi-currency cost attribution requires separate FX reconciliation before combining margins.

Use `/admin` for dated totals, cost/activity breakdowns, payment failures, outstanding invoices and audit history. Ledger search supports ID, internal account ID, reference, category, amount/date sort, page and currency. CSV and PDF exports apply the current filter and offset, bounded to 5,000 rows. Signed references and all provider credentials stay off the public UI. For a complete period close reconcile merchant payouts, bank statements, fees, invoices, disputed payments and taxes with a qualified financial operator.
