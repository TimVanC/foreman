-- 002: keep the model's decision-maker judgement, so retired founders don't outrank owners.
ALTER TABLE people ADD COLUMN IF NOT EXISTS is_decision_maker boolean;
