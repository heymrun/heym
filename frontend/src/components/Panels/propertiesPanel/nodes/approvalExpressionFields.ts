import type { ComputedRef } from "vue";

import type { WorkflowNode } from "@/types/workflow";
import { approvalFieldsOf, type ApprovalField, type ApprovalFieldKey } from "@/lib/approvalStep";
import {
  useOperationExpressionFields,
  type OperationExpressionFields,
} from "./operationExpressionFields";

/** Expression dialog navigation over the fields the chosen kind of question shows. */
export function useApprovalExpressionFields(
  node: ComputedRef<WorkflowNode | null>,
): OperationExpressionFields<ApprovalFieldKey, ApprovalField> {
  return useOperationExpressionFields<ApprovalFieldKey, ApprovalField>(
    node,
    "approval",
    approvalFieldsOf,
    (data) => data.approvalKind,
  );
}
