; KBS base: fact templates, same drug on several lines and generic interaction rule.
; kbs.py only translates the prescription into facts: all the reasoning is in the .clp files.

; ---------- Facts created from the prescription ----------

; Prescription line, numbered from 0
; label: drug and strength, e.g. "Metformine 1 000 mg" for "Metformine 1 000 mg : 1 cp matin et soir"
; name: label before the strength, e.g. "METFORMINE"
(deftemplate treatment
  (slot line)
  (slot label)
  (slot name (default "")))

; Drug cited on a line: one fact per word sequence of the label, lowercase without accents
; e.g. (prescribed (line 0) (drug "metformine")) for "Metformine 1 000 mg"
(deftemplate prescribed
  (slot line)
  (slot drug))

; ---------- Facts deduced by the rules ----------

; Alert for the pharmacist, with the prescription lines involved
(deftemplate alert
  (slot message)
  (multislot lines))

; ---------- Same drug on several lines ----------

; Often deliberate, to obtain a specific dosage.
; Fires for each pair of lines, but CLIPS ignores the identical alerts.
(defrule same-drug-several-lines
  (treatment (line ?l1) (name ?n&~""))
  (treatment (line ?l2&:(> ?l2 ?l1)) (name ?n))
  =>
  (bind ?lines (create$))
  (do-for-all-facts ((?t treatment)) (eq ?t:name ?n) (bind ?lines (create$ ?lines ?t:line)))
  (assert (alert (message (str-cat ?n " sur plusieurs lignes : association de dosages souvent volontaire pour obtenir une posologie précise, à signaler seulement si la dose totale est inhabituelle ou dépasse la dose maximale")) (lines ?lines))))

; ---------- Interactions (facts of generic_rules.clp) ----------

; Interaction between a drug of group a and a drug of group b
(deftemplate interaction
  (slot title)
  (slot level (default ""))
  (multislot drugs-a)
  (multislot drugs-b)
  (slot alert))

; The two drugs must be on distinct lines: a fixed combination triggers nothing.
; Low priority so the alerts of the personalized rules are listed first.
(defrule drug-interaction
  (declare (salience -10))
  (interaction (drugs-a $? ?a $?) (drugs-b $? ?b $?) (alert ?message))
  (prescribed (line ?la) (drug ?a))
  (prescribed (line ?lb&~?la) (drug ?b))
  =>
  (assert (alert (message ?message) (lines ?la ?lb))))
