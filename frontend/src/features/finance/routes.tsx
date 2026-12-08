import { Route } from "react-router-dom";

import { BillDetailPage, BillsList } from "./Bills";
import { LedgerDetailPage, LedgersList } from "./Ledgers";
import { RoleDetailPage, RolesList } from "./Roles";
import { RulesetDetailPage, RulesetsList } from "./Rulesets";
import { StatementDetailPage, StatementsList } from "./Statements";
import { StatementApprovalPage } from "./StatementApproval";
import { StatementFlowPage } from "./StatementFlow";
import { StatementReviewPage } from "./StatementReview";
import { TransactionDetailPage, TransactionsList } from "./Transactions";

// Finance surface. A statement is worked through two guided routes rather than
// its raw fields: `/new` + `/:id/edit` is the leader's submission flow
// (?stage=purpose → receipts → reimbursement → submit, ending in a handed-in
// statement or a saved draft), and `/:id/review` is the treasurer's review
// pipeline (?stage=expenses → bookings → payout). `/:id` stays the record view
// for everything else — full fieldsets, inlines and the summary PDF. Plus Belege
// (Bill) list/detail/create incl. proof upload; Buchungen (Transaction, read
// only); Konten (Ledger) CRUD. `/:id/approval` renders the approval record —
// which constraint the section's rules asked for, who may still sign it, who
// was excluded and why, and who signed. Rollen (RoleAssignment) CRUD and
// Regelwerke (RuleSet, read-only, with import and the dry run) are the
// section's finance store.
export const financeRoutes = (
  <>
    <Route path="finance/statements" element={<StatementsList />} />
    <Route path="finance/statements/new" element={<StatementFlowPage />} />
    <Route path="finance/statements/:id" element={<StatementDetailPage />} />
    <Route path="finance/statements/:id/edit" element={<StatementFlowPage />} />
    <Route path="finance/statements/:id/review" element={<StatementReviewPage />} />
    <Route path="finance/statements/:id/approval" element={<StatementApprovalPage />} />
    <Route path="finance/bills" element={<BillsList />} />
    <Route path="finance/bills/:id" element={<BillDetailPage />} />
    <Route path="finance/transactions" element={<TransactionsList />} />
    <Route path="finance/transactions/:id" element={<TransactionDetailPage />} />
    <Route path="finance/ledgers" element={<LedgersList />} />
    <Route path="finance/ledgers/:id" element={<LedgerDetailPage />} />
    <Route path="finance/roles" element={<RolesList />} />
    <Route path="finance/roles/:id" element={<RoleDetailPage />} />
    <Route path="finance/rulesets" element={<RulesetsList />} />
    <Route path="finance/rulesets/:id" element={<RulesetDetailPage />} />
  </>
);
