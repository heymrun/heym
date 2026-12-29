import asyncio
import uuid
from concurrent.futures import CancelledError, Future
from importlib import import_module
from threading import Event

from app.services.cancellation_bridge import CancellationBridge
from app.services.execution_cancellation import clear_execution, complete_execution
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.leading_dollar import resolve_leading_dollar_value


def _finish_sub_execution(
    execution_id: uuid.UUID,
    workflow_id: str,
    *,
    result: object = None,
    error: BaseException | None = None,
) -> None:
    """Hand anyone watching the sub-workflow a terminal event, then drop the handle.

    Without this the handle simply vanishes and the observer stream has nothing to find:
    the sub-workflow's history row is written under a different id by the parent's run.
    """
    _workflow_executor = import_module("app.services.workflow_executor")
    workflow_timeout_error = _workflow_executor.WorkflowTimeoutError
    workflow_cancelled_error = _workflow_executor.WorkflowCancelledError

    node_results = getattr(result, "node_results", []) if result is not None else []
    raw_outputs = getattr(result, "outputs", {}) if result is not None else {}
    outputs = dict(raw_outputs) if isinstance(raw_outputs, dict) else {}
    execution_time_ms = getattr(result, "execution_time_ms", 0.0) if result is not None else 0.0

    if isinstance(error, workflow_timeout_error):
        status = "error"
        outputs["error"] = str(error)
    elif isinstance(error, (workflow_cancelled_error, CancelledError, asyncio.CancelledError)):
        status = "cancelled"
        if "error" not in outputs:
            outputs["error"] = str(error) or "Workflow execution cancelled"
    elif error is not None:
        status = "error"
        outputs["error"] = str(error)
    elif result is not None:
        status = getattr(result, "status", "success")
    else:
        status = "error"
        outputs["error"] = "Sub-workflow did not run"

    payload: dict = {
        "type": "execution_complete",
        "workflow_id": workflow_id,
        "status": status,
        "outputs": outputs,
        "execution_time_ms": execution_time_ms,
        "node_results": node_results,
    }
    try:
        complete_execution(
            execution_id,
            workflow_id=uuid.UUID(workflow_id),
            result=payload,
        )
    except Exception:
        clear_execution(execution_id)


def execute(ctx: NodeExecutionContext) -> object:
    """Execute the execute node."""
    _workflow_executor = import_module("app.services.workflow_executor")
    ExecutionResult = _workflow_executor.ExecutionResult  # noqa: N806
    SubWorkflowExecution = _workflow_executor.SubWorkflowExecution  # noqa: N806
    WorkflowExecutor = _workflow_executor.WorkflowExecutor  # noqa: N806
    SUB_WORKFLOW_HITL_UNSUPPORTED = _workflow_executor.SUB_WORKFLOW_HITL_UNSUPPORTED  # noqa: N806
    WorkflowCancelledError = _workflow_executor.WorkflowCancelledError  # noqa: N806
    _BACKGROUND_WORKFLOW_EXECUTOR = _workflow_executor._BACKGROUND_WORKFLOW_EXECUTOR  # noqa: N806
    _BACKGROUND_NODE_EXECUTOR = _workflow_executor._BACKGROUND_NODE_EXECUTOR  # noqa: N806
    _register_sub_execution = _workflow_executor._register_sub_execution
    self = ctx.executor
    node_id = ctx.node_id
    inputs = ctx.inputs
    node_data = ctx.node_data

    execute_workflow_id = node_data.get("executeWorkflowId", "")
    execute_input_mappings = node_data.get("executeInputMappings", [])
    execute_input_template = node_data.get("executeInput", "")
    execute_do_not_wait = bool(node_data.get("executeDoNotWait", False))

    if execute_input_mappings and len(execute_input_mappings) > 0:
        execute_inputs = {}
        for mapping in execute_input_mappings:
            key = mapping.get("key", "")
            value_template = mapping.get("value", "")
            if value_template:
                if isinstance(value_template, str) and value_template.startswith("$"):
                    resolved_value = resolve_leading_dollar_value(
                        self, value_template, inputs, node_id
                    )
                else:
                    resolved_value = self.evaluate_message_template(value_template, inputs, node_id)
                execute_inputs[key] = resolved_value
            else:
                execute_inputs[key] = ""
    elif execute_input_template:
        if isinstance(execute_input_template, str) and execute_input_template.startswith("$"):
            transformed_input = resolve_leading_dollar_value(
                self, execute_input_template, inputs, node_id
            )
        else:
            transformed_input = self.evaluate_message_template(
                execute_input_template, inputs, node_id
            )
        if isinstance(transformed_input, str):
            execute_inputs = {"text": transformed_input}
        elif isinstance(transformed_input, dict):
            execute_inputs = transformed_input
        else:
            execute_inputs = {"value": transformed_input}
    else:
        first_input = self._first_visible_input(inputs)
        if isinstance(first_input, dict):
            execute_inputs = dict(first_input)
        else:
            execute_inputs = {"value": first_input}

    if execute_workflow_id and execute_workflow_id not in self.workflow_cache:
        # The run's cache leaves out a target that was deleted or has no nodes.
        raise ValueError(
            f"The workflow to execute ({execute_workflow_id}) was not found or has no nodes"
        )

    if execute_workflow_id:
        target_workflow = self.workflow_cache[execute_workflow_id]
        self._refresh_vars_context_cache()
        merged_global = (
            self._merged_global_context_cache
            if self._merged_global_context_cache is not None
            else {}
        )
        _sub_exec_id = uuid.uuid4()
        _exec_node_cancel_event = Event()
        bridge = CancellationBridge(
            self.cancel_event,
            _exec_node_cancel_event,
            bridge_name="_bridge_exec_node_cancel",
        )
        bridge_transferred = False
        try:
            sub_executor = WorkflowExecutor(
                nodes=target_workflow["nodes"],
                edges=target_workflow["edges"],
                workflow_cache=self.workflow_cache,
                test_mode=False,
                credentials_context=self.credentials_context,
                global_variables_context=merged_global,
                workflow_id=uuid.UUID(execute_workflow_id),
                trace_user_id=self.trace_user_id,
                actor_user_id=self.actor_user_id,
                sub_workflow_invocation_depth=self._sub_workflow_invocation_depth + 1,
                chat_turn_depth=self.chat_turn_depth,
                cancel_event=_exec_node_cancel_event,
                invoked_by_agent=self._invoked_by_agent,
                execution_id=str(_sub_exec_id),
                llm_session_id=self.llm_session_id,
                node_pool=_BACKGROUND_NODE_EXECUTOR,
                file_scope=self.file_scope,
                http_cookies=self.http_cookies,
            )
            sub_executor.run_actor = self.run_actor
            enriched_execute_inputs = {
                "headers": {},
                "query": {},
                "body": execute_inputs,
            }

            if execute_do_not_wait:
                wf_name = target_workflow.get("name", "")
                inputs_snap = dict(execute_inputs)
                bg_callback_done = Event()
                # Registered before submit so the dispatched run shows as running from its
                # first moment; without it the sub-workflow stays invisible until it ends.
                _register_sub_execution(
                    workflow_id=uuid.UUID(execute_workflow_id),
                    execution_id=_sub_exec_id,
                    event=_exec_node_cancel_event,
                    inputs=enriched_execute_inputs,
                    recoverable=False,
                )

                def _on_execute_do_not_wait_done(f: Future) -> None:
                    try:
                        WorkflowExecutor._record_bg_sub_workflow_done(
                            f,
                            self,
                            execute_workflow_id,
                            wf_name,
                            inputs_snap,
                            execution_id=str(_sub_exec_id),
                        )
                    finally:
                        bg_error = f.exception()
                        bg_result = None if bg_error else f.result()
                        if (
                            bg_result is not None
                            and getattr(bg_result, "status", None) == "pending"
                            and bg_error is None
                        ):
                            bg_error = ValueError(SUB_WORKFLOW_HITL_UNSUPPORTED)
                        _finish_sub_execution(
                            _sub_exec_id,
                            execute_workflow_id,
                            result=bg_result,
                            error=bg_error,
                        )
                        bg_callback_done.set()
                        bridge.close()

                try:
                    bg_future = _BACKGROUND_WORKFLOW_EXECUTOR.submit(
                        sub_executor.execute,
                        workflow_id=uuid.UUID(execute_workflow_id),
                        initial_inputs=enriched_execute_inputs,
                    )
                    bg_future.add_done_callback(_on_execute_do_not_wait_done)
                    bridge_transferred = True
                except Exception:
                    clear_execution(_sub_exec_id)
                    raise

                with self._bg_futures_lock:
                    self._bg_futures.append(
                        (
                            bg_future,
                            bg_callback_done,
                            execute_workflow_id,
                            wf_name,
                            inputs_snap,
                        )
                    )
                output = {"status": "dispatched", "workflow_id": execute_workflow_id}
            else:
                _register_sub_execution(
                    workflow_id=uuid.UUID(execute_workflow_id),
                    execution_id=_sub_exec_id,
                    event=_exec_node_cancel_event,
                    recoverable=False,
                )
                sub_error: BaseException | None = None
                sub_result: ExecutionResult | None = None
                try:
                    sub_result = sub_executor.execute(
                        workflow_id=uuid.UUID(execute_workflow_id),
                        initial_inputs=enriched_execute_inputs,
                    )
                    if sub_result.allow_downstream_pending:
                        sub_result.join_allow_downstream()
                except BaseException as exc:
                    sub_error = exc
                    raise
                finally:
                    is_unsupported_pending = (
                        sub_result is not None and getattr(sub_result, "status", None) == "pending"
                    )
                    sub_status = (
                        "error"
                        if is_unsupported_pending
                        else (getattr(sub_result, "status", "error") if sub_result else "error")
                    )
                    if is_unsupported_pending and sub_error is None:
                        sub_error = ValueError(SUB_WORKFLOW_HITL_UNSUPPORTED)
                    _finish_sub_execution(
                        _sub_exec_id,
                        execute_workflow_id,
                        result=sub_result,
                        error=sub_error,
                    )
                    if sub_result is not None:
                        masked_outputs, masked_rows = _workflow_executor.mask_sub_workflow_result(
                            sub_result, self.credentials_context
                        )
                        if is_unsupported_pending:
                            masked_outputs = dict(masked_outputs)
                            masked_outputs["error"] = SUB_WORKFLOW_HITL_UNSUPPORTED
                        sub_exec = SubWorkflowExecution(
                            workflow_id=execute_workflow_id,
                            inputs=execute_inputs,
                            outputs=masked_outputs,
                            status=sub_status,
                            execution_time_ms=sub_result.execution_time_ms,
                            node_results=masked_rows,
                            workflow_name=target_workflow.get("name", ""),
                            trigger_source=(
                                "AI Agents" if self._invoked_by_agent else "SUB_WORKFLOW"
                            ),
                            execution_id=str(_sub_exec_id),
                        )
                        with self.lock:
                            self.sub_workflow_executions.append(sub_exec)
                            self.sub_workflow_executions.extend(
                                sub_executor.sub_workflow_executions
                            )
                if is_unsupported_pending:
                    raise ValueError(SUB_WORKFLOW_HITL_UNSUPPORTED)

                if sub_result is not None and sub_result.status == "error":
                    error_msg = None
                    if isinstance(sub_result.outputs, dict) and sub_result.outputs.get("error"):
                        error_msg = sub_result.outputs["error"]
                    elif sub_result.node_results:
                        for nr in reversed(sub_result.node_results):
                            if isinstance(nr, dict) and nr.get("error"):
                                error_msg = nr["error"]
                                break
                            elif hasattr(nr, "error") and getattr(nr, "error"):
                                error_msg = getattr(nr, "error")
                                break
                    if not error_msg:
                        wf_name = target_workflow.get("name") or execute_workflow_id
                        error_msg = f"The executed workflow ({wf_name}) failed"
                    raise ValueError(str(error_msg))

                if sub_result is not None and sub_result.status == "cancelled":
                    cancelled_msg = "Workflow execution cancelled"
                    if isinstance(sub_result.outputs, dict) and sub_result.outputs.get("error"):
                        cancelled_msg = str(sub_result.outputs["error"])
                    raise WorkflowCancelledError(cancelled_msg)

                output = {
                    "workflow_id": execute_workflow_id,
                    "status": sub_result.status,
                    "outputs": sub_result.outputs,
                    "execution_time_ms": sub_result.execution_time_ms,
                }
        finally:
            if not bridge_transferred:
                bridge.close()
    else:
        output = execute_inputs
    return output
