/** Returns the Description field placeholder for Jira and Linear issue create/update forms. */
export function getIssueDescriptionPlaceholder(operation?: string): string {
  if (operation === "updateIssue") {
    return "Leave empty to keep the current description";
  }
  return "Optional description, e.g. $input.text";
}
