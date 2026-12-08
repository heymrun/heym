export const EVAL_SUITE_NAME_MAX_LENGTH = 255;

/**
 * Cuts a suite name to the API's 255-character limit by Unicode code points
 * so multi-byte characters such as emojis are never split in half.
 */
export function truncateEvalSuiteName(name: string): string {
  const chars = Array.from(name);
  if (chars.length <= EVAL_SUITE_NAME_MAX_LENGTH) return name;
  return chars.slice(0, EVAL_SUITE_NAME_MAX_LENGTH).join("");
}

export function buildEvalAgentSuiteName(workflowName: string, nodeLabel: string): string {
  return truncateEvalSuiteName(`${workflowName} - ${nodeLabel}`);
}

export function buildDefaultAgentSuiteName(agentLabel: string): string {
  return truncateEvalSuiteName(`${agentLabel} checks`);
}
