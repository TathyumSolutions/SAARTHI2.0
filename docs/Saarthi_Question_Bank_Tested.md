# Saarthi question bank - full questions, tested

Wording: **rewritten**. Every value is filled in, so each question can be pasted into the chat as it stands. Tested through the whole chat router with the demo database, Excel cards, policy documents and API connectors loaded (`python -m regression.run_regression --app --wording rewritten`).

Result key: PASS = right figures (and required facts); PARTIAL = some right; FAIL = wrong; ERROR = the app raised or gave up.

## NBFC Lending

Data as of 2026-08-22 (`--scale small` demo data).

### Simple (one table)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| TXT-S1 | How many active branches are there in each region? Show each region with its number of active branches. | Database | region / active_branches: North / 2; South / 8; West / 5 | PARTIAL (DB) |
| TXT-S2 | Which loan products have a maximum tenure of more than 60 months? Show product name and maximum tenure in months. | Database | product_code / product_name / max_tenure_months: HL / Home Loan / 300; LAP / Loan Against Property / 180; HLTU / Home Loan Top-up / 180; EDU / Education Loan / 120; NCL / New Car Loan / 84; MSME / MSME Business Loan / 84 | PASS (DB) |
| TXT-S3 | How many customers have KYC status 'Pending'? | Database | pending_kyc_customers = 414 | PARTIAL (DB) |
| TXT-S4 | What is the total disbursed amount of all loans with loan status 'Active'? | Database | total_disbursed = 2830921000.0 | PASS (DB) |
| TXT-S5 | How many collection receipts are there for payment mode 'UPI' and for payment mode 'NACH'? Show each of the two payment modes with its own count. | Database | payment_mode / receipts: NACH / 41365; UPI / 41728 | PASS (DB) |
| S1 | How many loans are there in each loan status, and what is the total disbursed amount for each status? | Database | loan_status / loans / total_disbursed: Active / 4162 / 2830921000.0; Closed / 4301 / 1921294000.0; Foreclosed / 262 / 186017000.0 | PASS (DB) |
| S2 | For loan applications with an applied date from 2026-04-01 to 2026-06-30, show the number of applications and the total requested amount for each application status. | Database | status / applications / total_requested: Approved / 275 / 148711000.0; Rejected / 89 / 52745000.0; Withdrawn / 29 / 14481000.0 | PASS (DB) |
| S3 | List the 10 payables with status 'Pending' and a due date before 2026-08-22, highest amount first. Show invoice number, payable type, payee name, amount and due date. | Database | 10 rows with columns invoice_number, payable_type, payee_name, amount, due_date. | PASS (DB) |

### Medium (joins, grouping, dates)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| TXT-M1 | For each loan product category, what is the total disbursed amount and the average interest rate of all loans? Show category, total disbursed amount and average interest rate. | Database | 9 rows with columns category, total_disbursed, avg_interest_rate. | PASS (MULTI) |
| TXT-M2 | Which 10 branches have the most loans with the NPA flag set? For each, show branch name, number of NPA loans, and NPA share % = NPA loans at the branch / all loans at the branch x 100. Use the branch that booked the loan. | Database | 10 rows with columns branch_name, npa_loans, npa_share_pct. | PARTIAL (DB) |
| TXT-M3 | For each loan product, what is the application approval rate, calculated as Approved applications / (Approved + Rejected) x 100, leaving 'Withdrawn' applications out? Also list the 3 most common rejection reasons across all rejected applications. | Database | 12 rows with columns product_name, approval_rate_pct. | PASS (DB) |
| TXT-M4 | Which 10 agents sourced the most loans disbursed in the last financial year (disbursement date from 2025-04-01 to 2026-03-31)? The sourcing agent is the agent recorded on the loan's application. Show agent name, number of loans and total sanctioned amount. | Database | 10 rows with columns agent_name, disbursed_loans, total_sanctioned. | PARTIAL (DB) |
| TXT-M5 | For customers who have at least one loan with status 'Active', what are the average CIBIL score and average monthly income by occupation? Count each customer once. | Database | 7 rows with columns occupation, avg_cibil_score, avg_monthly_income. | PARTIAL (DB) |
| M1 | For each month from 2026-02-01 to 2026-07-31, by branch region (branch that booked the loan) and loan product category, how many loans were disbursed and what was the total disbursed amount? Show zero for combinations with no loans. | Database | 162 rows with columns region, category, month, loans, disbursed. | PASS (DB) |
| M2 | For installments with a due date from 2026-04-01 to 2026-06-30, what percentage of the EMI due had been collected by 2026-08-22? Collected = principal component + interest component of collections dated on or before 2026-08-22, matched to the installment. Show region and product name for the 10 lowest percentages. | Database | 10 rows with columns region, product_name, collected_pct. | PARTIAL (DB) |
| M3 | For each agent with at least 20 applications decided (status 'Approved' or 'Rejected') with a decision date after 2025-08-22 and on or before 2026-08-22, what is the approval rate (Approved / decided x 100)? Show agent code, agent name, the agent's home branch, decided applications and approval rate for the 10 agents with the lowest rate. | Database | 5 rows with columns agent_code, agent_name, home_branch, decided, approval_rate_pct. | FAIL (DB) |

### Complicated (multi-step, windows, reconciliation)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| TXT-C1 | Group loans by disbursement month and product. For each group, what percentage of loans had an installment with more than 90 days past due, where that installment reached 91 days past due within 12 months of the loan's disbursement date? Show disbursement month, product name, number of loans and that percentage. | Database | 1102 rows with columns cohort_month, product_name, loans, pct_crossed_90dpd. | FAIL (DB) |
| TXT-C2 | For each region and each month from 2025-08-01 to 2026-07-31, what is the collection efficiency %, defined as 100 x total collections received in the month (total amount) / total EMI due on installments due in that month? Use the branch that booked the loan. Which regions had efficiency fall three months in a row? | Database | 36 rows with columns region, month, collection_efficiency_pct. | FAIL (DB) |
| TXT-C3 | On the latest NPA snapshot date, what is the total provisioning amount by asset classification and loan product category? Also, which 5 branches have the highest total provisioning as a percentage of total outstanding principal on that date? | Database | 21 rows with columns asset_classification, category, total_provisioning. | PASS (DB) |
| TXT-C4 | An agent's loans are the loans whose application names that agent. Which agents have an NPA rate (share of their loans with the NPA flag) more than twice the NPA rate of all loans booked at the agent's home branch? For each, show agent code, agent name, both NPA rates and the total of their 'Agent Commission' payables with status 'Paid' or 'Pending'. | Database | 16 rows with columns agent_code, agent_name, agent_npa_rate_pct, branch_npa_rate_pct, commission. | FAIL (DB) |
| TXT-C5 | Which loans have a disbursed amount different from the sum of their 'Disbursement' transactions in the transactions ledger, or a 'Processing Fee' total that differs by more than Rs 1 from sanctioned amount x the product's processing fee % / 100? | Database | No rows - the correct answer is "none". | FAIL (DB) |
| C1 | For each disbursement quarter and product, what share of loans had any of their first 6 installments paid more than 30 days after the due date, as of 2026-08-22? An installment not paid by 2026-08-22 counts as late if 2026-08-22 is more than 30 days after its due date; only installments due by 2026-08-22 count. Show quarter, product name, number of loans, late loans and % late. | Database | 372 rows with columns disbursement_quarter, product_name, loans, loans_late, pct_late, cohort_complete. | FAIL (DB) |
| C2 | As of 2026-08-22, find installments due on or before 2026-08-22 where the amount paid on the repayment schedule differs by more than Rs 1 from the principal + interest components of the collections recorded against that installment up to 2026-08-22. Label each as 'Paid without receipt' (paid or partially paid but no collection recorded) or 'Amount gap', and rank the top 20 by rupee gap within each branch. | Database | 166 rows with columns branch_name, rank_in_branch, loan_account_number, installment_number, exception_type, gap. | FAIL (DB) |
| C3 | For loans with status 'Active', as of 2026-08-22, which have conflicting values: current DPD not equal to the days since the oldest unpaid installment's due date, NPA flag not matching whether current DPD is above 90, or the latest NPA snapshot classification on or before 2026-08-22 not matching that (Standard only when DPD is 90 or less)? | Database | 1060 rows with columns loan_account_number, current_dpd, derived_dpd, npa_flag, asset_classification. | FAIL (DB) |

### Two source types

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| T1 | Using the volume slabs in the agent commission slab spreadsheet (below Rs 10 lakh, Rs 10 lakh to 50 lakh, Rs 50 lakh to 2 crore, above Rs 2 crore), how many active agents fall into each slab based on the amount of their sourced loans disbursed from 2026-04-01 to 2026-06-30? Show agents with no disbursements separately. | Spreadsheet, Database | slab / active_agents: 0 - no volume / 18; 1 - Below Rs 10L / 32; 2 - Rs 10L-50L / 25; 3 - Rs 50L-2Cr / 1 Answer must state: "10L", "50L", "2Cr". | FAIL (MULTI) |
| T2 | On the latest NPA snapshot on or before 2026-08-22, show the provisioning % used for each asset classification and DPD bucket, with the number of loans and how many have a provisioning amount that does not equal outstanding principal x provisioning %. Which of these rates need review against the IRACP provisioning policy document? | Policy document, Database | 7 rows with columns asset_classification, dpd_bucket, provisioning_pct, loans, amount_mismatches. Answer must state: "0.40%", "SMA-2", "review". | PASS (MULTI) |
| T3 | The agent commission slab spreadsheet says a product policy caps Gold Loan and LAP commission at 1.5%. Does any Gold Loan or LAP slab rate in the spreadsheet exceed 1.5%, and does the IRACP provisioning policy document confirm such a cap? | Policy document, Spreadsheet | Answer must state: "1.29%", "1.5%", "not provided". | PARTIAL (MULTI) |

### All source types (database + spreadsheet + document)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| A1 | For loan LN000000172 (sourced by an agent), what are its current DPD, DPD bucket and asset classification; how must interest income be treated for it under the IRACP provisioning policy; and what commission rate does the agent commission slab spreadsheet give for its product and the agent's slab? | Policy document, Spreadsheet, Database | 1 rows with columns loan_account_number, current_dpd, dpd_bucket, asset_classification, product_code, agent_code, agent_master_rate, card_rate_pct. Answer must state: "cash basis", "reversed", "Sub-Standard". | PASS (MULTI) |
| A2 | For agent-sourced loans disbursed from 2026-04-01 to 2026-06-30, compare each loan's 'Agent Commission' payables with the expected commission from the agent commission slab spreadsheet (disbursed amount x slab rate, with the slab set by the agent's disbursements from 2026-01-01 to 2026-03-31). Which differ, and what is each loan's current asset classification? | Policy document, Spreadsheet, Database | 142 rows with columns loan_account_number, product_code, disbursed_amount, expected_commission, payable_commission, classification. Answer must state: "review", "clawback". | FAIL (MULTI) |
| A3 | For agent AGT000018, what commission does the agent commission slab spreadsheet give on the loans they sourced that were disbursed from 2026-04-01 to 2026-06-30, by product (slab set by their disbursements from 2026-01-01 to 2026-03-31)? Which of their sourced loans have the NPA flag set, and how must interest income be treated on those under the IRACP provisioning policy? | Policy document, Spreadsheet, Database | product_code / loans / disbursed / card_commission: GL / 1 / 441000.0 / 4145.4; HL / 1 / 1065000.0 / 9052.5; MSME / 1 / 980000.0 / 8232.0; NCL / 1 / 1878000.0 / 17277.6 Answer must state: "cash basis", "reversed". | FAIL (GENERAL) |

### External APIs

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| F1 | According to the World Bank, what is India's lending interest rate for the most recent year that has a value, and which year is it? | External API | Answer must state: "8.57", "2022". | PARTIAL (API) |
| F2 | Which district and state does PIN code 411001 belong to? | External API | Answer must state: "Pune", "Maharashtra". | FAIL (API) |
| F3 | For branch BR0013, show agent-sourced loans disbursed from 2022-01-01 to 2022-12-31 by product, with number of loans, total disbursed amount and amount-weighted average interest rate, and the gap between that rate and India's 2022 lending interest rate from the World Bank. | Database, Policy document, Spreadsheet, External API | 12 rows with columns product_code, loans, disbursed, weighted_rate, gap_pp. Answer must state: "8.57". | FAIL (MULTI) |

### Should be refused (the data cannot answer them)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| R1 | Which restructured accounts are in the portfolio? | Database | Say the data cannot answer this rather than invent figures. Answer must state: "restructur". | PASS (FILES) |
| R2 | What is the net commission payable after part-prepayments in the first 90 days? | Database | Say the data cannot answer this rather than invent figures. Answer must state: "prepayment". | FAIL (DB) |
| R3 | How much interest income was reversed for NPA accounts last quarter? | Database | Say the data cannot answer this rather than invent figures. Answer must state: "accrual". | FAIL (DB) |

## Manufacturing

Data as of 2026-08-25 (`--scale small` demo data).

### Simple (one table)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| S1 | How many machines are in each status (Running, Idle, Under Maintenance, Breakdown, Decommissioned)? | Database | status / machines: Breakdown / 5; Decommissioned / 4; Idle / 19; Running / 64; Under Maintenance / 8 | PASS (DB) |
| S2 | For purchase orders with an order date from 2026-04-01 to 2026-06-30, show the number of purchase orders and their total amount for each PO status. | Database | status / purchase_orders / total_value: Approved / 1 / 1418559.13; Cancelled / 1 / 1152836.6; Received / 9 / 17484064.93 | PASS (DB) |
| S3 | List the 10 payables with status 'Pending' and a due date before 2026-08-25, highest amount first. Show invoice number, payable type, payee name, amount and due date. | Database | 3 rows with columns invoice_number, payable_type, payee_name, amount, due_date. | PASS (DB) |

### Medium (joins, grouping, dates)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| M1 | For each supplier with at least 3 purchase orders received (received date after 2025-08-25 and on or before 2026-08-25), what percentage of those POs were received on or before their expected delivery date? Show supplier code, supplier name, the supplier's home plant, number of received POs and on-time %, for the 10 suppliers with the lowest on-time %. | Database | 2 rows with columns supplier_code, supplier_name, home_plant, received_pos, on_time_pct. | PASS (DB) |
| M2 | Using the production log for log dates from 2026-02-01 to 2026-07-31, what was the monthly rejection rate by plant region and product category? Rejection rate % = 100 x total rejected quantity / total produced quantity. Show region, product category, month and rejection rate %. | Database | 158 rows with columns region, category, month, rejection_rate_pct. | FAIL (MULTI) |
| M3 | For machine downtime events dated 2026-04-01 to 2026-06-30, show for each plant and machine type: total downtime hours of all its events, total maintenance cost of all its events, and how many of those events have criticality 'High' or 'Critical'. The totals must include Low and Medium events too. | Database | 10 rows with columns plant_name, machine_type, downtime_hours, maintenance_cost, high_or_critical_events. | PARTIAL (DB) |

### Complicated (multi-step, windows, reconciliation)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| C1 | For every purchase order, take as benchmark the average unit price of the 3 most recent earlier purchase orders for the same raw material with status 'Approved' or 'Received'. List the POs whose unit price is more than 15% above that benchmark (only where 3 earlier POs exist), with PO number, material code, unit price, benchmark, % above benchmark, supplier name, receiving plant, requester name and the total amount of payables linked to the PO. | Database | 4 rows with columns po_number, material_code, unit_price, benchmark, pct_above, supplier_name, plant_name, requester, payable_amount. | FAIL (DB) |
| C2 | Treat production orders whose status is not 'Cancelled' or 'Rejected' as valid. Put each customer in a cohort by the calendar quarter of their first valid order. For each cohort and each of the next 1 to 4 quarters, show the cohort size, how many cohort customers placed a valid order in that quarter, that number as a % of cohort size, and the cumulative shipment invoice amount per cohort customer up to that quarter (excluding 'Returned' shipments). | Database | 124 rows with columns cohort_quarter, quarter_offset, cohort_size, repeat_customers, repeat_pct, cum_invoiced_per_customer, quarter_complete. | FAIL (DB) |
| C3 | For production orders with status 'Completed', find these exceptions: (1) produced quantity on the order differs from total produced quantity in the production log; (2) good quantity (produced minus rejected) differs from total quantity shipped, excluding 'Returned' shipments; (3) total 'Sales Invoice' amount in the transactions ledger differs from shipped value (quantity shipped x unit price) by more than Rs 1; (4) 'Sales Invoice' total exceeds 'Payment Received' total by more than Rs 1. Express each gap in rupees (quantity gaps x the order's unit price) and list the top 20 exceptions by rupee gap within each plant. | Database | 200 rows with columns plant_name, rank_in_plant, order_number, exception_type, rupee_gap. | FAIL (DB) |

### Two source types

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| T1 | Put each active supplier into a rating band by quality rating, using the vendor rating card spreadsheet's bands (Excellent 4.5 to 5.0, Good 3.5 to 4.4, Acceptable 2.5 to 3.4, Below Threshold below 2.5), and count the active suppliers in each band. | Spreadsheet, Database | rating_band / active_suppliers: Acceptable / 27; Below Threshold / 8; Excellent / 18; Good / 23 Answer must state: "Excellent", "Below Threshold". | FAIL (MULTI) |
| T2 | Which purchase orders with an order date from 2026-07-01 to 2026-07-31 and status 'Rejected' or 'Cancelled' have no rejection reason recorded, and what does the vendor management policy require when a purchase order is rejected? | Policy document, Database | No rows - the correct answer is "none". Answer must state: "reason code". | PASS (MULTI) |
| T3 | Compare the payment terms in the vendor rating card spreadsheet with the standard payment terms in the vendor management policy document. Do they agree? | Policy document, Spreadsheet | Answer must state: "45 days", "15", "90", "advance payment". | FAIL (GENERAL) |

### All source types (database + spreadsheet + document)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| A1 | What is supplier SUP000060's quality rating, which rating band, empanelment tier and payment terms does the vendor rating card give for that rating, and what does the vendor management policy require for a supplier at that rating? | Policy document, Spreadsheet, Database | supplier_code = SUP000060, supplier_name = Mitesh Sawhney, quality_rating = 2.1, is_active = True, rating_band = Below Threshold Answer must state: "Below Threshold", "improvement plan", "advance payment". | FAIL (MULTI) |
| A2 | Which active suppliers have a quality rating below 2.5 (Below Threshold on the vendor rating card), and how many purchase orders does each have with an order date after 2026-07-26 and on or before 2026-08-25 (show zero where there are none)? What do the vendor rating card and the vendor management policy say about such suppliers? | Policy document, Spreadsheet, Database | 8 rows with columns supplier_code, quality_rating, recent_pos. Answer must state: "re-audit", "improvement plan". | FAIL (MULTI) |
| A3 | How many active suppliers with a quality rating of 4.5 or higher (the Excellent band) have plant PLT0009 as their home plant? What PO priority and payment terms does the vendor rating card give Excellent suppliers, and does the vendor management policy allow other plants to use them? | Policy document, Spreadsheet, Database | excellent_active_suppliers = 5 Answer must state: "45 days", "logistics feasibility", "urgent". | PARTIAL (MULTI) |

### External APIs

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| F1 | What is the current exchange rate from US dollars to Indian rupees, in INR per 1 USD? | External API | Answer must state: "INR". | FAIL (API) |
| F2 | What are the driving distance and estimated driving time between Pune (73.8567, 18.5204) and Mumbai (72.8777, 19.0760)? | External API | Answer must state: "146". | PASS (API) |
| F3 | For supplier SUP000019, list the purchase orders with an order date from 2026-04-01 to 2026-06-30 by receiving plant, with PO number, order date and total amount in INR. | Database, Policy document, Spreadsheet, External API | receiving_plant = Hubballi Assembly Plant 4, po_number = PO00000067, order_date = 2026-06-22, total_amount = 1418559.13 | PASS (DB) |

### Should be refused (the data cannot answer them)

| ID | Question | Sources | Correct answer | Result |
|---|---|---|---|---|
| R1 | What is each supplier's full scorecard, including responsiveness? | Database | Say the data cannot answer this rather than invent figures. Answer must state: "responsiveness". | FAIL (MULTI) |
| R2 | Which suppliers were below threshold for two consecutive quarters? | Database | Say the data cannot answer this rather than invent figures. Answer must state: "history". | FAIL (DB) |
| R3 | What are each supplier's agreed payment terms? | Database | Say the data cannot answer this rather than invent figures. Answer must state: "payment terms". | PASS (MULTI) |
