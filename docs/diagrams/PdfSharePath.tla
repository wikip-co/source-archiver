---------------------- MODULE PdfSharePath ----------------------
VARIABLES stage, localHashValid, checked
vars == <<stage, localHashValid, checked>>
Init == /\ stage = "start" /\ localHashValid \in BOOLEAN /\ checked = FALSE
Gate == /\ stage = "start"
        /\ stage' = IF localHashValid THEN "yes" ELSE "no"
        /\ UNCHANGED <<localHashValid, checked>>
Work == /\ stage = "yes" /\ stage' = "work"
        /\ UNCHANGED <<localHashValid, checked>>
Check == /\ stage = "work" /\ stage' = "check"
         /\ checked' \in BOOLEAN /\ UNCHANGED localHashValid
Finish == /\ stage = "check"
          /\ stage' = IF checked THEN "done" ELSE "failed"
          /\ UNCHANGED <<localHashValid, checked>>
Stop == /\ stage \in {"done", "no", "failed"} /\ UNCHANGED vars
StorageError == /\ stage = "work" /\ stage' = "no"
        /\ checked' = FALSE /\ UNCHANGED localHashValid
Next == StorageError \/ Gate \/ Work \/ Check \/ Finish \/ Stop
Prerequisite == stage \in {"yes", "work", "check", "done"} => localHashValid
Completion == stage = "done" => (localHashValid /\ checked)
NoFalseSuccess == stage = "failed" => ~checked
========================================================================
