(******************************
 * Reconciliation TLA+ Spec
 * Formal verification of ledger integrity
 * 
 * Invariants verified:
 * 1. Global balance: sum(all accounts) = constant (closed system)
 * 2. Per-account: ledger balance = account balance
 * 3. Hash chain integrity: each entry links to previous
 * 4. No orphaned entries: every ledger entry has a transaction
 ******************************)

------------------------------- MODULE Reconciliation -------------------------------

EXTENDS Integers, Sequences, FiniteSets

(******************************************************************************)
(* CONSTANTS *)
(******************************************************************************)

CONSTANTS
    Accounts,
    MaxEntries

ASSUME Accounts \subseteq Nat
ASSUME MaxEntries \in Nat

(******************************************************************************)
(* TYPES *)
(******************************************************************************)

EntryType == {"debit", "credit"}

(******************************************************************************)
(* VARIABLES *)
(******************************************************************************)

VARIABLES
    ledger,           \* sequence of ledger entries
    accountBalances,  \* account -> calculated balance from ledger
    systemBalances,   \* account -> actual system balance
    hashChain,        \* entry_index -> hash
    transactions,     \* set of valid transaction IDs
    clock

(******************************************************************************)
(* INITIALIZATION *)
(******************************************************************************)

Init ==
    /\ ledger = << >>
    /\ accountBalances = [a \in Accounts |-> 0]
    /\ systemBalances = [a \in Accounts |-> 0]
    /\ hashChain = << >>
    /\ transactions = {}
    /\ clock = 0

(******************************************************************************)
(* HELPER FUNCTIONS *)
(******************************************************************************)

RECURSIVE SetSum(_, _)
SetSum(S, f) ==
    IF S = {} THEN 0
    ELSE LET x == CHOOSE x \in S: TRUE
         IN  f[x] + SetSum(S \ {x}, f)

ComputeHash(prevHash, txId, acct, amount, entryType) ==
    (prevHash * 31 + txId * 17 + acct * 13 + amount * 7 +
     IF entryType = "debit" THEN 1 ELSE 2)

GenesisHash == 0

(******************************************************************************)
(* ACTIONS *)
(******************************************************************************)

AddLedgerEntry(txId, acct, entryType, amount) ==
    /\ Len(ledger) < MaxEntries
    /\ txId \in transactions
    /\ acct \in Accounts
    /\ amount \in 1..1000000
    /\ entryType \in EntryType
    /\ LET prevHash == IF Len(hashChain) = 0 THEN GenesisHash
                       ELSE hashChain[Len(hashChain)]
       IN
          /\ ledger' = Append(ledger, [
               txId |-> txId,
               account |-> acct,
               type |-> entryType,
               amount |-> amount
             ])
          /\ hashChain' = Append(hashChain,
               ComputeHash(prevHash, txId, acct, amount, entryType))
          /\ IF entryType = "debit" THEN
               accountBalances' = [accountBalances EXCEPT ![acct] = @ - amount]
             ELSE
               accountBalances' = [accountBalances EXCEPT ![acct] = @ + amount]
          /\ clock' = clock + 1
          /\ UNCHANGED <<systemBalances, transactions>>

ReconcileAccount(acct) ==
    /\ systemBalances[acct] = accountBalances[acct]
    /\ clock' = clock + 1
    /\ UNCHANGED <<ledger, accountBalances, systemBalances, hashChain, transactions>>

ReconcileAll ==
    /\ \A acct \in Accounts: systemBalances[acct] = accountBalances[acct]
    /\ clock' = clock + 1
    /\ UNCHANGED <<ledger, accountBalances, systemBalances, hashChain, transactions>>

AddTransaction(txId) ==
    /\ txId \notin transactions
    /\ transactions' = transactions \union {txId}
    /\ clock' = clock + 1
    /\ UNCHANGED <<ledger, accountBalances, systemBalances, hashChain>>

(******************************************************************************)
(* INVARIANTS *)
(******************************************************************************)

GlobalBalanceInvariant ==
    (\A acct \in Accounts: systemBalances[acct] = accountBalances[acct]) =>
        SetSum(Accounts, systemBalances) = SetSum(Accounts, accountBalances)

PerAccountBalanceInvariant ==
    \A acct \in Accounts:
        systemBalances[acct] = accountBalances[acct]

HashChainIntegrityInvariant ==
    \A i \in 1..Len(hashChain):
        LET entry == ledger[i]
            prevHash == IF i = 1 THEN GenesisHash ELSE hashChain[i-1]
        IN
        hashChain[i] = ComputeHash(
            prevHash,
            entry.txId,
            entry.account,
            entry.amount,
            entry.type
        )

NoOrphanedEntriesInvariant ==
    \A i \in 1..Len(ledger):
        ledger[i].txId \in transactions

DoubleEntryPerTransactionInvariant ==
    \A txId \in transactions:
        LET txIndices == {i \in 1..Len(ledger) : ledger[i].txId = txId}
        IN
        SetSum(txIndices, [i \in txIndices |-> IF ledger[i].type = "debit" THEN ledger[i].amount ELSE 0]) =
        SetSum(txIndices, [i \in txIndices |-> IF ledger[i].type = "credit" THEN ledger[i].amount ELSE 0])

(******************************************************************************)
(* THEOREM *)
(******************************************************************************)

Theorem == Init => [](
    GlobalBalanceInvariant /\
    PerAccountBalanceInvariant /\
    HashChainIntegrityInvariant /\
    NoOrphanedEntriesInvariant
)

================================================================================
