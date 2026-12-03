from __future__ import annotations

from app.models.incidents import SuccessCriteria, TrialResult


class OutcomeVerifier:
    def check(
        self,
        criteria: SuccessCriteria,
        trial_pieces: int,
        defective: int
    ) -> TrialResult:
        if trial_pieces < 0 or defective < 0 or defective > trial_pieces:
            raise ValueError("Defective pieces must be between 0 and the number of trial pieces.")
        passed = trial_pieces >= criteria.trial_pieces and defective <= criteria.allowed_defects
        return TrialResult(trial_pieces=trial_pieces, defective=defective, passed=passed)