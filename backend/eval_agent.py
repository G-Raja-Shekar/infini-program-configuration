import asyncio
import json
import time
from pathlib import Path
from typing import Dict, Any, List
import os

import pandas as pd
from dotenv import load_dotenv

from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import LLMJudge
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
        
        # Build rubric based on whether write_tool is expected
        if "write_tool" in expected_tools:
            rubric = f"""
                    Evaluate if the agent called the correct tools and used correct parameters.
                    
                    Expected tool calls: {', '.join(expected_tools)}
                    Expected write_tool parameters: {json.dumps(expected_write_params, indent=2)}
                    
                    The output contains:
                    - "tool_calls": list of tools called
                    - "write_tool_params": parameters sent to write_tool
                    
                    PASS if:
                    1. Correct tools were called ({', '.join(expected_tools)})
                    2. write_tool parameters match expected (same operation, fields, values)
                    3. Extra fields in actual params are acceptable
                    4. Field order doesn't matter
                    5. The intent of the values matches like "2025-12-25" vs "2025-12-25T00:00:00.000Z or 500000 vs "500000 Rupees"
                    6. Response field is not mandatory to match, it is okay if it is missing
                    
                    FAIL if:
                    - Wrong tools called
                    - Missing required tools
                    - Different operation in write_tool
                    - Missing critical fields
                    - Wrong values
                    """
            expected_output = json.dumps(expected_write_params, indent=2)
        else:
            # Read-only test case (no write_tool expected)
            rubric = f"""
                    Evaluate if the agent called the correct tools and provided the expected response.
                    
                    Expected tool calls: {', '.join(expected_tools)}
                    Expected agent response: {expected_response}
                    
                    The output contains:
                    - "tool_calls": list of tools called
                    - "agent_response": agent's text response
                    
                    PASS if:
                    1. Correct tools were called ({', '.join(expected_tools)})
                    2. Agent response semantically matches expected response
                    3. No unexpected write_tool calls
                    
                    FAIL if:
                    - Wrong tools called
                    - write_tool was called when it shouldn't be
                    - Agent response doesn't match expected meaning
                    """
            expected_output = expected_response
        
        # Create Case with LLM judge evaluator
        case = Case(
            name=test_id,
            inputs=user_input,
            expected_output=expected_output,
            evaluators=[
                LLMJudge(
                    rubric=rubric,
                    include_input=True,
                    include_expected_output=True,
                    model=MODEL_NAME
                )
            ]
        )
        cases.append(case)
    
    # Create Dataset
    dataset = Dataset(cases=cases)
    
    # Run evaluation
    print(f"Running evaluation SEQUENTIALLY (one test at a time)...\n")
    
    # Wrapper function that returns formatted output for LLM judge
    async def agent_wrapper(user_input: str) -> str:
        result = await run_agent(user_input, agent)
        # Return formatted string that LLM can evaluate
        return json.dumps({
            "tool_calls": result["tool_calls"],
            "write_tool_params": result["write_tool_params"],
            "agent_response": result["agent_response"]
        }, indent=2)
    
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
