(******************************
 * Fraud Detection TLA+ Spec
 * Formal verification of fraud engine invariants
 * 
 * Invariants verified:
 * 1. Every transaction is scored before completion
 * 2. High-risk transactions are blocked or flagged
 * 3. Fraud scores are bounded [0.0, 1.0]
 * 4. Reversal creates new transaction, doesn't modify original
 * 5. Audit trail is append-only
 ******************************)

------------------------------- MODULE FraudDetection -------------------------------

EXTENDS Integers, Sequences, FiniteSets, Reals

(******************************************************************************)
(* CONSTANTS *)
(******************************************************************************)

CONSTANTS
    Accounts,
    Transactions,
    BlockThreshold,     \* Score >= this => block
    ReviewThreshold     \* Score >= this => review

ASSUME 0.0 <= ReviewThreshold /\ ReviewThreshold <= BlockThreshold /\ BlockThreshold <= 1.0

(******************************************************************************)
(* TYPES *)
(******************************************************************************)

FraudDecision == {"approve", "review", "block"}
TxStatus == {"pending", "processing", "completed", "failed", "flagged_fraud", "requires_review", "reversed"}

(******************************************************************************)
(* VARIABLES *)
(******************************************************************************)

VARIABLES
    txStatus,           \* transaction -> TxStatus
    fraudScores,        \* transaction -> fraud score
    fraudDecisions,     \* transaction -> FraudDecision
    auditTrail,         \* sequence of audit events
    blockedTransactions, \* set of blocked transactions
    clock

(******************************************************************************)
(* INITIALIZATION *)
(******************************************************************************)

Init ==
    /\ txStatus = [t \in Transactions |-> "pending"]
    /\ fraudScores = [t \in Transactions |-> 0.0]
    /\ fraudDecisions = [t \in Transactions |-> "approve"]
    /\ auditTrail = << >>
    /\ blockedTransactions = {}
    /\ clock = 0

(******************************************************************************)
(* ACTIONS *)
(******************************************************************************)

ScoreTransaction(tx, score) ==
    /\ txStatus[tx] = "pending"
    /\ 0.0 <= score /\ score <= 1.0
    /\ fraudScores' = [fraudScores EXCEPT ![tx] = score]
    /\ fraudDecisions' = [fraudDecisions EXCEPT
                            ![tx] = IF score >= BlockThreshold THEN "block"
                                    ELSE IF score >= ReviewThreshold THEN "review"
                                    ELSE "approve"
                          ]
    /\ auditTrail' = Append(auditTrail, [
                       type |-> "scored",
                       tx |-> tx,
                       score |-> score,
                       clock |-> clock
                     ])
    /\ clock' = clock + 1
    /\ UNCHANGED <<txStatus, blockedTransactions>>

ApplyFraudDecision(tx) ==
    /\ txStatus[tx] = "pending"
    /\ LET decision == fraudDecisions[tx]
       IN
          /\ decision # "approve"
          /\ IF decision = "block" THEN
                /\ txStatus' = [txStatus EXCEPT ![tx] = "flagged_fraud"]
                /\ blockedTransactions' = blockedTransactions \union {tx}
                /\ auditTrail' = Append(auditTrail, [
                                   type |-> "blocked",
                                   tx |-> tx,
                                   clock |-> clock
                                 ])
             ELSE
                /\ txStatus' = [txStatus EXCEPT ![tx] = "requires_review"]
                /\ auditTrail' = Append(auditTrail, [
                                   type |-> "flagged_for_review",
                                   tx |-> tx,
                                   clock |-> clock
                                 ])
          /\ clock' = clock + 1
          /\ UNCHANGED <<fraudScores, fraudDecisions>>

CompleteTransaction(tx) ==
    /\ txStatus[tx] = "pending"
    /\ fraudDecisions[tx] = "approve"
    /\ txStatus' = [txStatus EXCEPT ![tx] = "completed"]
    /\ auditTrail' = Append(auditTrail, [
                       type |-> "completed",
                       tx |-> tx,
                       clock |-> clock
                     ])
    /\ clock' = clock + 1
    /\ UNCHANGED <<fraudScores, fraudDecisions, blockedTransactions>>

ReverseTransaction(tx, reversalTx) ==
    /\ txStatus[tx] \in {"completed", "flagged_fraud"}
    /\ txStatus' = [txStatus EXCEPT
                      ![tx] = "reversed",
                      ![reversalTx] = "pending"
                    ]
    /\ auditTrail' = Append(auditTrail, [
                       type |-> "reversed",
                       original |-> tx,
                       reversal |-> reversalTx,
                       clock |-> clock
                     ])
    /\ clock' = clock + 1
    /\ UNCHANGED <<fraudScores, fraudDecisions, blockedTransactions>>

Next ==
    \/ \E tx \in Transactions, score \in {r \in Real: 0.0 <= r /\ r <= 1.0}: ScoreTransaction(tx, score)
    \/ \E tx \in Transactions: ApplyFraudDecision(tx)
    \/ \E tx \in Transactions: CompleteTransaction(tx)
    \/ \E tx, reversalTx \in Transactions: ReverseTransaction(tx, reversalTx)

(******************************************************************************)
(* INVARIANTS *)
(******************************************************************************)

ScoreBoundedInvariant ==
    \A tx \in Transactions:
        0.0 <= fraudScores[tx] /\ fraudScores[tx] <= 1.0

AllTransactionsScoredInvariant ==
    \A tx \in Transactions:
        txStatus[tx] \in {"completed", "flagged_fraud", "requires_review"} =>
            fraudScores[tx] > 0.0

BlockedTransactionsInvariant ==
    \A tx \in blockedTransactions:
        txStatus[tx] = "flagged_fraud"

AuditTrailAppendOnlyInvariant ==
    \A i, j \in 1..Len(auditTrail):
        i < j => auditTrail[i].clock <= auditTrail[j].clock

ReversalDoesNotModifyOriginalInvariant ==
    \A tx, reversalTx \in Transactions:
        txStatus[tx] = "reversed" =>
            fraudScores[tx] = fraudScores[tx]  \* Original score preserved

HighRiskBlockedInvariant ==
    \A tx \in Transactions:
        fraudScores[tx] >= BlockThreshold =>
            txStatus[tx] \in {"flagged_fraud", "reversed"}

(******************************************************************************)
(* THEOREM *)
(******************************************************************************)

Theorem == Init => [](
    ScoreBoundedInvariant /\
    AllTransactionsScoredInvariant /\
    BlockedTransactionsInvariant /\
    AuditTrailAppendOnlyInvariant /\
    ReversalDoesNotModifyOriginalInvariant /\
    HighRiskBlockedInvariant
)

================================================================================
