; Ramipril + spironolactone : risque d'hyperkaliémie
(defrule ramipril-spironolactone
  (prescribed (line ?l1) (drug "ramipril"))
  (prescribed (line ?l2&~?l1) (drug "spironolactone"))
  =>
  (assert (alert (message "Interaction ramipril + spironolactone : risque d'hyperkaliémie, surveiller la kaliémie") (lines ?l1 ?l2))))
