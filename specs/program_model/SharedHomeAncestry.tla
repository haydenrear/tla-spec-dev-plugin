------------------------- MODULE SharedHomeAncestry -------------------------
EXTENDS Naturals, FiniteSets
\* One retained bare store. Each live id represents one registered checkout.
\* Add, Reparent and Retire are serialized by the store lock. Git data loss
\* during an individual retirement is covered separately by AnnounceThenDelete.
CONSTANTS Homes, NoParent, GuardLeaf, GuardCycle
VARIABLES live, parent
vars == <<live, parent>>

Init == /\ live = {}
        /\ parent = [h \in Homes |-> NoParent]

RECURSIVE Ancestors(_, _)
Ancestors(h, n) ==
    IF n = 0 \/ h = NoParent THEN {}
    ELSE {parent[h]} \cup Ancestors(parent[h], n - 1)

Add(h, p) ==
    /\ h \notin live /\ p \in live \cup {NoParent}
    /\ live' = live \cup {h}
    /\ parent' = [parent EXCEPT ![h] = p]

Reparent(h, p) ==
    /\ h \in live /\ parent[h] # NoParent /\ p \in live /\ h # p
    /\ GuardCycle => h \notin Ancestors(p, Cardinality(Homes))
    /\ parent' = [parent EXCEPT ![h] = p]
    /\ UNCHANGED live

Retire(h) ==
    /\ h \in live
    /\ GuardLeaf => (\A child \in live : parent[child] # h)
    /\ live' = live \ {h}
    /\ parent' = [parent EXCEPT ![h] = NoParent]

Next == \E h \in Homes :
    Retire(h) \/ (\E p \in Homes \cup {NoParent} : Add(h, p) \/ Reparent(h, p))
Spec == Init /\ [][Next]_vars
ParentPresent == \A h \in live : parent[h] \in live \cup {NoParent}
Acyclic == \A h \in live : h \notin Ancestors(h, Cardinality(Homes))
=============================================================================
