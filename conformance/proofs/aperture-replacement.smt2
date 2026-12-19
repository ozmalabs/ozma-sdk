; One arbitrary target/dependency pair. All facts initially present, the
; reverse index agrees with the old set, then we replace and revoke this fact.
; Counterexample for accumulating index: sat. Replacement: unsat.
(set-logic QF_UF)
(declare-const old Bool)
(declare-const current Bool)
(declare-const indexed Bool)
(assert (= indexed old))
(define-fun obsolete () Bool (and old (not current)))
(define-fun retained () Bool (and indexed (not obsolete)))
(define-fun expected () Bool (not current))
(push 1)
(assert (distinct (not (or indexed current)) expected))
(check-sat)
(pop 1)
(assert (distinct (not (or retained current)) expected))
(check-sat)
