import { register as registerSettings } from './plugin-settings.mjs';
import { register as registerResponseValidation } from './response-validation/register.mjs';
import { register as registerContextHandoff } from './context-handoff.mjs';
import { register as registerReviewProgress } from './review-progress.mjs';
import { register as registerPromptOutput } from './prompt-output.mjs';

export function register(on) {
  registerSettings(on);
  registerResponseValidation(on);
  registerContextHandoff(on);
  registerReviewProgress(on);
  registerPromptOutput(on);
}
