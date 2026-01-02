import asyncio
import json
import time
from pathlib import Path
from typing import Dict, Any, List
import os

import pandas as pd
from dotenv import load_dotenv

from pydantic_evals import Case, Dataset
from program_configuration import ProgramConfigurationAgent

import logfire
# ---------------- ENV SETUP ----------------
load_dotenv()

logfire.configure(
    token=os.environ["LOGFIRE_TOKEN"], 
    service_name="program-config-agent", 
    scrubbing=False
)
logfire.instrument_pydantic_ai()

# ---------------- CONFIG ----------------
JSON_PATH = Path("eval_data.json")
MODEL_NAME = "google-gla:gemini-2.5-flash"

# ---------------- GLOBAL AGENT INSTANCE ----------------
# Single agent instance used across all tests (linked/sequential)
agent = ProgramConfigurationAgent()


from pydantic_evals.evaluators import LLMJudge, Evaluator, EvaluationResult
# ---------------- DETERMINISTIC EVALUATORS ----------------
# 1. Tool calls must match exactly

class ToolsMatch(Evaluator):
    def evaluate(self, ctx):
        output = ctx.output
        expected = ctx.expected_output

        actual = set(output.get("tool_calls", []))
        expected_set = set(expected.get("tool_calls", []))

        if actual != expected_set:
            raise AssertionError(
                f"Expected tools {expected_set}, got {actual}"
            )

        return True

# 2. Write-tool parameters (structure, not meaning)

class WriteParamsMatch(Evaluator):
    def evaluate(self, ctx):
        output = ctx.output
        expected = ctx.expected_output

        actual = output.get("write_tool_params", {})
        expected_params = expected.get("Expected_write_tool_params", {})

        # No write expected
        if not expected_params:
            if actual:
                raise AssertionError(
                    "write_tool was called but not expected"
                )
            return True

        # Only check that the set of keys matches (ignore 'value' and 'response')
        ignore_keys = {"value", "response"}
        expected_keys = set(expected_params.keys()) - ignore_keys
        actual_keys = set(actual.keys()) - ignore_keys
        if actual_keys != expected_keys:
            raise AssertionError(
                f"Field keys mismatch: expected {expected_keys}, got {actual_keys}"
            )
        return True


# ---------------- AGENT WRAPPER ----------------
async def run_agent(user_input: str, agent: ProgramConfigurationAgent) -> Dict[str, Any]:
    """
    Run the agent and extract tool call parameters from the RunResult.
    """
    try:
        # Run the agent
        with logfire.span("agent_execution", user_input=user_input):
            response = await agent.process_request(user_input)
            state = agent.get_current_state()
            
            # Extract tool calls from the last RunResult
            tool_call_info = agent.get_last_tool_calls()
        
        # Debug: Check agent state after execution
        has_program = agent.program_data is not None
        print(f"✓ Test complete. State exists: {has_program}")
        if not has_program:
            print(f"⚠️  WARNING: Agent state is None after test with input: {user_input}")
    
        logfire.info(
            "agent_execution_complete",
            tool_calls=tool_call_info['tool_calls'],
            write_params=tool_call_info['write_params']
        )
        
        return {
            "tool_calls": tool_call_info['tool_calls'],
            "read_tool_params": tool_call_info['read_params'],
            "write_tool_params": tool_call_info['write_params'],
            "agent_response": response,
            "state": state
        }
    except Exception as e:
        print(f"❌ ERROR in run_agent: {e}")
        import traceback
        traceback.print_exc()
        raise


# ---------------- MAIN EVAL ----------------
async def evaluate():
    """Run linked sequential test cases using pydantic_evals Dataset."""
    
    # Load test cases from JSON
    with open(JSON_PATH, "r") as f:
        data = json.load(f)
    
    test_cases = data["test_cases"]
    
    print(f"\n{'='*80}")
    print(f"🚀 LINKED EVALUATION - Sequential Test Cases (pydantic_evals)")
    print(f"{'='*80}")
    print(f"Loaded {len(test_cases)} linked test cases from {JSON_PATH}")
    print(f"Test IDs: {[t['id'] for t in test_cases]}")
    print(f"Each test builds on previous state (NO agent reset between tests)\n")
    

    # Convert JSON test cases to pydantic_evals Cases
    cases = []
    for test in test_cases:
        test_id = test["id"]
        user_input = test["user"]
        expected_tools = test["tool_calls"]
        expected_write_params = test.get("Expected_write_tool_params", {})
        expected_response = test.get("agent_response", "")

        # Deterministic evaluators always run
        deterministic_evaluators = [
            ToolsMatch(),
            WriteParamsMatch(),
        ]

        # LLMJudge for semantic value equivalence ONLY (for write_tool value)
        semantic_value_judge = LLMJudge(
            rubric="""
            Evaluate whether the ACTUAL write_tool value is semantically
            equivalent to the EXPECTED value.

            Examples of equivalence:
            - "1st jan 2026" == "2026-01-01T00:00:00.000Z"
            - "50000" == "50000 Rupees"
            - "₹50,000" == "50000 Rupees"

            Ignore formatting, units, casing, and representation.
            Focus only on intent and meaning.
            """,
            include_expected_output=True,
            assertion={
                "evaluation_name": "semantic_value_match",
                "include_reason": True,
            },
            model=MODEL_NAME
        )

        # Compose evaluators: deterministic first, then LLMJudge for value
        evaluators = deterministic_evaluators.copy()
        # Only add LLMJudge if write_tool is expected
        if "write_tool" in expected_tools and expected_write_params.get("value") is not None:
            evaluators.append(semantic_value_judge)

        # Use the full test dict as expected for deterministic evaluators
        case = Case(
            name=test_id,
            inputs=user_input,
            expected_output=test,  # pass the whole test dict for deterministic evaluators
            evaluators=evaluators
        )
        cases.append(case)

    # Create Dataset
    dataset = Dataset(cases=cases)
    
    # Run evaluation
    print(f"Running evaluation SEQUENTIALLY (one test at a time)...\n")
    
    # Wrapper function that returns structured output for evaluators
    async def agent_wrapper(user_input: str) -> dict:
        result = await run_agent(user_input, agent)
        return {
            "tool_calls": result["tool_calls"],
            "write_tool_params": result["write_tool_params"],
            "agent_response": result["agent_response"]
        }
    
    # ⚠️ IMPORTANT: Force sequential execution by setting max_concurrency=1
    # This ensures tests run one at a time, maintaining state between them
    report = await dataset.evaluate(agent_wrapper, max_concurrency=1)
    
    # Print report
    print(f"\n{'='*80}")
    print(f"📊 EVALUATION REPORT")
    print(f"{'='*80}\n")
    report.print()
    
    # Save results - extract from report object
    output_json = JSON_PATH.parent / "eval_results.json"
    output_excel = JSON_PATH.parent / "eval_results.xlsx"
    
    # Access report data - try different possible attributes
    results = []
    
    # Try to extract results from report
    if hasattr(report, 'results'):
        case_results = report.results
    elif hasattr(report, 'test_results'):
        case_results = report.test_results
    elif hasattr(report, 'cases'):
        case_results = report.cases
    else:
        # Fallback: inspect report structure
        print(f"\nℹ️ Report attributes: {[attr for attr in dir(report) if not attr.startswith('_')]}")
        print(f"ℹ️ Skipping detailed result extraction - see report above")
        case_results = []
    
    # Convert report to structured data
    for idx, case_result in enumerate(case_results):
        try:
            # ReportCase has attributes directly (name, inputs, output, assertions, scores)
            test_id = case_result.name
            user_input = case_result.inputs
            output = case_result.output
            expected = case_result.expected_output

            # print(f"\n--- Extracting result for case {test_id} ---")
            # print(f"Assertions type: {type(case_result.assertions)}, value: {case_result.assertions}")
            # print(f"Scores type: {type(case_result.scores)}, value: {case_result.scores}")
            # print(f"Evaluator failures: {case_result.evaluator_failures}")
            
            # Check if test passed - multiple ways to determine this
            # assertions is a dict: {'LLMJudge': EvaluationResult(value=True/False, reason="...")}
            assertions_dict = case_result.assertions
            
            # Extract evaluator result
            if assertions_dict and isinstance(assertions_dict, dict):
                # Get first evaluator result (we only have one LLMJudge per case)
                first_evaluator_result = list(assertions_dict.values())[0]
                pass_ = first_evaluator_result.value  # True/False
                reason = first_evaluator_result.reason  # Detailed reason from LLM
            else:
                # Fallback for other assertion types
                has_failures = bool(case_result.evaluator_failures)
                if isinstance(assertions_dict, str):
                    pass_ = assertions_dict == "✔"
                elif isinstance(assertions_dict, bool):
                    pass_ = assertions_dict
                elif isinstance(assertions_dict, list):
                    pass_ = all(assertions_dict)
                else:
                    pass_ = not has_failures
                reason = "Passed" if pass_ else f"Failed - {case_result.evaluator_failures}"
            
            # Get score from scores dict/object
            scores = case_result.scores
            if isinstance(scores, dict):
                score = scores.get('score', 1.0 if pass_ else 0.0)
            elif hasattr(scores, 'score'):
                score = scores.score
            else:
                score = 1.0 if pass_ else 0.0
            
            result_dict = {
                "test_id": test_id,
                "user_input": user_input,
                "output": output[:200] if isinstance(output, str) else str(output)[:200],
                "expected": expected[:200] if isinstance(expected, str) else str(expected)[:200],
                "pass": pass_,
                "score": score,
                "reason": reason
            }
            results.append(result_dict)
        except Exception as e:
            print(f"⚠️ Error extracting result {idx}: {e}")
            import traceback
            traceback.print_exc()
            continue
    
    if results:
        # Save as JSON
        with open(output_json, "w") as f:
            json.dump(results, f, indent=2)
        
        # Save as Excel
        df = pd.DataFrame(results)
        df.to_excel(output_excel, index=False)
        
        print(f"\n📄 Results saved to:")
        print(f"   - {output_json}")
        print(f"   - {output_excel}")
    else:
        print(f"\nℹ️ Could not extract detailed results - see printed report above")
    
    print(f"\n{'='*80}\n")


if __name__ == "__main__":
    asyncio.run(evaluate())
