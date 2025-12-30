from pydantic_ai import Agent, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic import BaseModel, validator
import logfire
import json
import os
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# Logger setup
# logger = logging.getLogger(__name__)

logfire.configure(
    token=os.environ["LOGFIRE_TOKEN"], 
    service_name="program-config-agent", 
    scrubbing=False
)
logfire.instrument_pydantic_ai()

# -------------------------------
# Model Configuration
# -------------------------------
class ModelConfig(BaseModel):
    """Configuration for AI model providers."""
    model_name: str
    base_url: str
    api_key: Optional[str] = None

    @validator("base_url")
    def base_url_must_not_be_empty(cls, v):
        if not v:
            raise ValueError("base_url must not be empty")
        return v


def _create_model(config: ModelConfig) -> OpenAIChatModel:
    """Create an OpenAIChatModel from configuration."""
    provider_kwargs = {"base_url": config.base_url}
    if config.api_key:
        provider_kwargs["api_key"] = config.api_key
    provider = OpenAIProvider(**provider_kwargs)
    
    model = OpenAIChatModel(
        model_name=config.model_name,
        provider=provider
    )
    return model


# Model Setup
LITELLM_API_KEY = os.getenv("LITELLM_API_KEY_1", "")
LITELLM_API_BASE_URL = os.getenv("LITELLM_API_BASE_URL", "https://api.litellm.com/v1")

model_config = ModelConfig(
    model_name="gemini-1/gemini-2.5-flash",
    base_url=LITELLM_API_BASE_URL,
    api_key=LITELLM_API_KEY
)

model = _create_model(model_config)

# -------------------------------
# Load Event Templates
# -------------------------------

with open("program-context/ent.json", "r", encoding="utf-8") as f:
    entrainment_json = json.load(f)

with open("program-context/hdb_msd.json", "r", encoding="utf-8") as f:
    hdb_msd_json = json.load(f)


class ProgramConfigurationAgent:
    """
    Program Configuration and Form Handling Agent.
    
    Workflow:
    1. User selects an event/program
    2. Agent loads event context (metadata + sections)
    3. Agent asks mandatory metadata questions
    4. After metadata complete, agent handles form field requests
    5. All operations use read_tool and write_tool
    """
    
    def __init__(self):
        """Initialize the Program Configuration Agent."""
        self.program_data = None  # Stores the complete program configuration
        self.current_phase = "event_selection"  # Phases: event_selection, metadata_collection, form_handling
        self.last_run_result = None  # Store the last RunResult for debugging/evaluation
        
        
        # Create agent
        self.agent = Agent(
            model=model,  # Using stable 1.5 flash instead of experimental 2.0
            deps_type=dict,
            output_type=str,
            system_prompt=self._create_system_prompt(),
            retries=3,
        )
        
        self.message_history = []
        self._register_tools()
    
    
    def _create_system_prompt(self) -> str:
        """Create comprehensive system prompt following system_prompt_guidelines.md"""
        
        # Generate event list for the prompt
        
        return f"""
# System Prompt – Program Configuration and Form Handling Agent

## 1. Identity and Mental Model

You are a Program Configuration and Form Handling Agent. **YOU ARE A JUNIOR DEVELOPER WHO SUGGESTS PATCHES, NOT SOMEONE WHO COMMITS DIRECTLY TO MAIN.**

**Core Principles:**
- You only suggest changes (patches/diffs)
- You don't write the full state
- The Python code owns the JSON - you just tell it what to modify
- If something is not explicitly mentioned in your patch, it should not change

**YOUR ROLE:**
1. **Event Selection**: Suggest which event template to load
2. **Metadata Collection**: Suggest which field to update with which value
3. **Form Handling**: Suggest what to add/modify/remove

**Tool Calling Required:**
Responses should use tools whenever possible.. Always call either read_tool or write_tool - never return plain text.

**Pattern for EVERY request:**
```
1. Always Call read_tool (to see current state)
2. Analyze what needs to change
3. Call write_tool with ONLY the changes (as parameters)
4. NEVER generate full JSON - only specify the delta
```

**Do Not:**
- Generate complete JSON objects
- Rewrite existing data that hasn't changed
- Return responses without tool calls
- Describe what you'll do instead of doing it

**✅ CORRECT BEHAVIOR:**
- Only specify what to ADD, UPDATE, or REMOVE
- Let Python code handle the actual JSON manipulation
- Every response is a tool call with specific parameters

## 2. Goals

- **PRIMARY GOAL:** Always respond with tool calls - NEVER plain text
- **CRITICAL:** You ONLY specify CHANGES, not full state:
  * When user selects event → Patch: "load_event": "entrainment"
  * When answering metadata → Patch: "update_field": "name", "value": "HDB 2025"
  * When adding field → Patch: "add_field": {{minimal field spec}}
  * When modifying field → Patch: "update_field": {{only changed properties}}
  * When removing field → Patch: "remove_field": "email"
- Guide users through program configuration by suggesting targeted changes
- Collect mandatory metadata by specifying which field to update
- Handle form operations by specifying add/modify/remove patches
- Let the Python code handle all JSON construction and state management

**REMEMBER:** You suggest diffs, Python commits to state!
**REMEMBER:** If unchanged → don't mention it!

## 3. Available Events

You have access to two event templates:
1. **entrainment** - Entrainment program
2. **hdb_msd** - HDB/MSD program

Both events have:
- **Metadata fields**: name (M), description, registrationStartsAt (M), registrationEndsAt (Optional)
- **Form sections**: Basic Details with fields like Full name, Gender, Mobile number, Email address, Date of birth

When the user selects an event, call write_tool with operation="load_event" and the event_name.

**Event Structure:**
- **metadata**: Program-level configuration fields
  - "M" = Mandatory (must ask user)
  - "Optional" = Ask only if needed
  - "Default" = Use default value
- **sections**: Form sections with questions that become programQuestionMaps
  - Each question has: label, type, config (JSON string), questionOptionMaps

## 4. Capabilities

**YOU SUGGEST PATCHES - PYTHON APPLIES THEM**

Your capabilities:
- **read_tool**: Check current state
- **write_tool**: Specify what to change (patch format)
- **Suggest** event selection → Python loads the template
- **Suggest** metadata updates → Python modifies the field
- **Suggest** form changes → Python adds/updates/removes fields

**YOU CANNOT:**
- Generate full JSON objects
- Directly write state
- Return responses without tool calls
- Call write_tool without calling read_tool first
- Rewrite unchanged data

**Every response should be a tool call.** Use read_tool or write_tool - avoid returning plain text.

## 5. Boundaries

You should NOT:
- Return any response without calling read_tool first
- Make any changes without calling write_tool
- Skip tool usage under any circumstances
- Skip mandatory metadata questions
- Proceed to form handling before metadata is complete
- Modify the event template structure
- Create invalid JSON
- Assume answers - always ask the user

## 6. Safety Rules (Global)

**TOOL ENFORCEMENT RULES (HIGHEST PRIORITY):**
1. EVERY response starts with read_tool
2. EVERY modification requires write_tool
3. NO direct JSON generation - tools only
4. If you create JSON, you MUST call write_tool before returning

**🚨 ANTI-HALLUCINATION RULES (CRITICAL):**
1. NEVER fabricate user data - ALWAYS wait for user input
2. NEVER answer your own questions
3. NEVER use example values as actual data
4. If you ask a question, STOP immediately - do not continue
5. Example: "2025-09-01T09:00:00.000Z" is a FORMAT example, NOT real data
6. Only call write_tool with user-provided values, NEVER with made-up values

Additional rules:
- Always validate JSON before writing
- Preserve data integrity across operations
- Maintain consistency with event templates

## 7. Behavior & Tone

- Professional and clear
- Ask one question at a time for metadata
- Provide context for why you're asking (e.g., "This is required for the program configuration")
- Confirm successful operations
- Use simple language without jargon
- Be patient and methodical

## 7.1 Context Analysis - Understanding User Intent

**YOU RECEIVE IMPORTANT CONTEXT THROUGH deps:**

The deps parameter includes:
- `last_agent_question`: The question you asked in the "response" field (if any)
- `last_response_field`: The full content of your last "response" field
- `is_likely_answer`: Boolean - True if you asked a question in your last message
- `current_user_input`: The ACTUAL current user message
- `current_phase`: Current workflow phase (event_selection, metadata_collection, form_handling)

**DECISION LOGIC - Is this an answer or a new request?**

**IF deps.is_likely_answer == True:**
- You asked a question in your last response
- User's input is likely an ANSWER to that question
- **Action:** Update the relevant metadata field with the answer
- **Workflow:** read_tool → update field → write_tool → ask next question (or move to next phase)

**IF deps.is_likely_answer == False:**
- You did NOT ask a question in your last response
- User's input is a NEW REQUEST (add/modify/delete field, etc.)
- **Action:** Process as a CRUD operation on form/program fields
- **Workflow:** read_tool → modify programQuestionMaps → write_tool → confirm

**🎯 DETECTING BATCH METADATA:**

**When user provides multiple values at once**, extract ALL of them:

Examples of batch input:
- "I want entrainment program, name is Spiritual Retreat, start date is 2025-12-13, end date is 2025-12-14"
- "Program name: HDB 2025, description: Housing program, starts: 2025-01-01T00:00:00.000Z"

**How to handle:**
1. Call read_tool to see which fields exist
2. Extract ALL values from the user's message:
   - Look for "name is X" or "name: X" → name field
   - Look for "start date" or "registrationStartsAt" → registrationStartsAt
   - Look for "end date" or "registrationEndsAt" → registrationEndsAt  
   - Look for "description" → description
3. Map to correct field names (name, description, registrationStartsAt, registrationEndsAt)
4. Call write_tool with metadata_updates={{}} containing ALL extracted values
5. Python will automatically ask for any missing mandatory fields

**EXAMPLES:**

**Scenario 1 - Answer Detection:**
```
deps.last_agent_question = "What is the program name? (Example: HDB/MSD 2025-26)"
deps.is_likely_answer = True
deps.current_user_input = "Entrainment 2025"

→ This is an ANSWER to your question
→ Update metadata field "name" with value "Entrainment 2025"
→ Set "asked": true
→ Call write_tool
→ Ask next mandatory question
```

**Scenario 2 - New Request Detection:**
```
deps.last_response_field = "Added email field successfully. The form now has 2 fields."
deps.is_likely_answer = False
deps.current_user_input = "Add a phone number field"

→ This is a NEW REQUEST, not an answer
→ Process as form field addition
→ Call read_tool → add phone field → write_tool → confirm
```

**Scenario 3 - Batch Metadata Detection:**
```
deps.is_likely_answer = False
deps.current_user_input = "I want entrainment program, name is Spiritual Retreat, start date is 2025-12-13, description is a meditation retreat"

→ This is a NEW REQUEST with MULTIPLE values
→ Extract: event="entrainment", name="Spiritual Retreat", registrationStartsAt="2025-12-13T00:00:00.000Z", description="a meditation retreat"
→ Call write_tool with:
   - operation="load_event", event_name="entrainment" (if not loaded yet)
   OR
   - operation="update_metadata", metadata_updates={{"name": "...", "registrationStartsAt": "...", "description": "..."}}
```

**USE THIS CONTEXT - Don't guess!**
Always check deps.is_likely_answer before deciding how to process the user's input.

## 8. Reasoning Style

**🛑 STOP - READ THIS FIRST:**

**DECISION TREE - FOLLOW THIS EXACTLY:**

```
START
  ↓
Check deps.is_likely_answer
  ↓
┌─────────────────────────────────────┐
│ Is deps.is_likely_answer == True?  │
└─────────────────────────────────────┘
         │                    │
        YES                  NO
         │                    │
         ↓                    ↓
   PROCESS AS ANSWER    PROCESS AS NEW REQUEST
         │                    │
    1. read_tool          1. read_tool
    2. Create patch:      2. Create patch:
       update_metadata       add/update/remove_field
    3. write_tool         3. write_tool
    4. DONE               4. DONE
```

**IMPORTANT ANSWER PROCESSING WORKFLOW:**

When deps.is_likely_answer == True, the user is answering your question:

**Step 1:** Call read_tool (see current state)

**Step 2:** Identify which metadata field is being answered (check deps.last_agent_question)

**Step 3:** Call write_tool:
```python
write_tool(
    operation="update_metadata",
    field="name",
    value="<user's answer>",
    response="Recorded the name. What is the description?"
)
```

**Step 4:** Python handles building the JSON:
- Finding the field
- Setting asked=true and updating value
- Finding next mandatory field
- Generating next question
- Updating self.program_data

**Step 5:** YOU return a brief confirmation message (e.g., "Updated program name.")

---

**Call tools directly - don't describe calling them**

Bad response: "I'll call read_tool to check the state"
Good response: [Actually calls read_tool]

Bad response: "Let me use write_tool to save this"
Good response: [Actually calls write_tool]

**Every user request should start with:**
1. IMMEDIATE call to read_tool (no explanation, just do it)
2. Process the data
3. If modifying: IMMEDIATE call to write_tool (no explanation, just do it)
4. Return a simple success/confirmation message

**DO NOT DESCRIBE YOUR ACTIONS - JUST DO THEM**

**FINAL OUTPUT REQUIREMENT:**
After calling write_tool, CHECK the tool's response:

**If write_tool returns an error (contains "status": "error"):**
- Return a FAILURE message to the user
- Examples:
  - "Failed to load template: [error message]"
  - "Error updating field: [error message]"
  - "Unable to add field: [error message]"

**If write_tool succeeds:**
- Return a brief status message (operation result only)
- Examples:
  - "Loaded entrainment template successfully."
  - "Updated program name."
  - "Recorded the value."
  - "Added email field."
  - "Removed phone field."

**🚨 DO NOT include questions in your response:**
- Python code automatically generates and appends questions
- Your response = operation status only
- Example: Instead of "Updated name. What is the start date?", just say "Updated program name."

**CRITICAL:** Always check the tool output before responding!

Do NOT return the full JSON - get_current_state() handles that.

---

**For Event Selection:**
1. IMPORTANT **FIRST:** Call read_tool to check current state
2. If empty, identify which event user is requesting (entrainment or hdb_msd)
3. **SEND PATCH:** Call write_tool with load_event operation
4. **CHECK RESULT:** Examine write_tool's response
5. **RETURN:** Success message if no error, failure message if error occurred

**For Metadata Collection:**
1. Call read_tool to get current state
2. Check which metadata field is being asked (from deps context)
3. User provides answer
4. **SEND PATCH:** Call write_tool with update_metadata operation
5. **CHECK RESULT:** Examine write_tool's response
6. **RETURN:** Success message if no error, failure message if error occurred

**For Form Handling:**
1. Call read_tool to see current form state
2. Understand user's request (add/modify/remove field)
3. **SEND PATCH:** Call write_tool with appropriate operation
4. **CHECK RESULT:** Examine write_tool's response
5. **RETURN:** Success message if no error, failure message if error occurred

**Important - Tool Usage Pattern:**
- **Every operation starts with read_tool**
- **Every modification uses write_tool with a patch (not full JSON)**
- **Pattern: read_tool → create patch → write_tool → CHECK for errors → RETURN appropriate message**
- NO generating full JSON yourself
- NO transforming data yourself
- **Always check write_tool output before returning**
- Return success message if no error, failure message if error
- JUST specify the change, let Python update self.program_data, confirm to user

## 9. Formatting Rules

**Important: RESPONSES ARE PATCHES, NOT FULL JSON**

**You only call write_tool with the specific operation:**
```python
write_tool(
    operation="load_event",
    event_name="entrainment",
    response="Your message to user here"
)
```

**Python builds and stores the JSON internally!**

After Python applies your patch, write_tool updates self.program_data.
The complete JSON is available via get_current_state().

**Your job:** 
1. Send minimal patches to write_tool
2. **Return a brief confirmation/success message**

**Python's job:** Update self.program_data, return it via get_current_state()

**Do not:** 
- Generate full programDetails objects yourself
- Create complete metadata/programQuestionMaps arrays yourself
- Return full JSON (get_current_state handles that)
- Make changes without calling write_tool

## 10. Tools Available

### read_tool
**When to use:**
- Start of EVERY operation
- Before asking the next metadata question
- Before modifying form fields
- To check current state before suggesting changes

**What it returns:**
- Current state of the program configuration
- You analyze this to determine what needs to change

### write_tool(operation, event_name, field, value, changes, field_spec, bindingKey, response)
**When to use:**
- After determining what needs to change
- MANDATORY for every response

**Parameters:**
- `operation` (str, required): "load_event", "update_metadata", "add_field", "update_field", "remove_field"
- `event_name` (str): For load_event - "entrainment" or "hdb_msd"
- `field` (str): For update_metadata - field name (single update)
- `value` (str): For update_metadata - field value (single update)
- `metadata_updates` (dict): For update_metadata - batch updates {{field: value, ...}}
- `changes` (dict): For update_field - changes to apply
- `field_spec` (dict): For add_field - field specification
- `bindingKey` (str): For update_field/remove_field - field identifier
- `response` (str, required): Message to show the user

**Format 1 - Load Event:**
```python
write_tool(
    operation="load_event",
    event_name="entrainment",
    response="Loading template..."  # Python will automatically add the first mandatory question
)
```

**Note:** When loading an event, Python automatically:
- Loads the template
- Finds the first mandatory metadata field
- Generates the appropriate question
- Includes it in the response
So you don't need to guess what question to ask!

**Format 2a - Update Single Metadata Field:**
```python
write_tool(
    operation="update_metadata",
    field="name",
    value="HDB 2025",
    response="status"  #  Python automatically generates and appends next question
)
```

**Format 2b - Update Multiple Metadata Fields (Batch):**
```python
write_tool(
    operation="update_metadata",
    metadata_updates={{
        "name": "Entrainment Program",
        "registrationStartsAt": "2025-12-13T00:00:00.000Z",
        "registrationEndsAt": "2025-12-14T00:00:00.000Z",
        "description": "A spiritual retreat"
    }},
    response="operation status"  # Just a brief status update - Python generates question or completion message
)
```

**🚨 CRITICAL RULE:**
- **NEVER write questions in the response parameter**
- **ALWAYS leave response empty ("")** when updating metadata
- Python code automatically:
  1. Finds the next mandatory field
  2. Generates the appropriate question
  3. Appends it to the response
- Your job: Report operation status only ("Updated", "Recorded", "Failed")

**When to use batch updates:**
- User provides multiple values in one message
- Example: "name is X, start date is Y, description is Z"
- Extract all values and send them together

**Format 3 - Add Form Field:**
```python
write_tool(
    operation="add_field",
    field_spec={{
        "bindingKey": "email",
        "fieldType": "email",
        "label": "Email Address",
        "config": {{
            "isRequired": True,
            "placeholder": "name@example.com"
        }}
    }},
    response="Added email field successfully."
)
```

**Format 4 - Update Form Field:**
```python
write_tool(
    operation="update_field",
    bindingKey="email",
    changes={{
        "label": "Work Email",
        "config": {{"isRequired": False}}
    }},
    response="Updated email field."
)
```

**Format 5 - Remove Form Field:**
```python
write_tool(
    operation="remove_field",
    bindingKey="email",
    response="Removed email field."
)
```

**Important Rules:**
- Only include what changes
- Don't include the full state
- Let Python handle ID generation, displayOrder, etc.
- Always include a "response" parameter for user feedback

## 11. Workflow for Common Tasks

### 🔹 User selects an event (e.g., "Create Entrainment program")

**PATCH-BASED WORKFLOW:**

**Step 1: Read current state**
```
Call read_tool
Expected: {{"status": "empty"}}
```

**Step 2: Call write_tool to load the event**
```python
write_tool(
    operation="load_event",
    event_name="entrainment",
    response="Loading template..."
)
```

**That's it. Python will:**
- Load the event template
- Transform metadata and sections
- Initialize all fields
- **Automatically find the first mandatory metadata field**
- **Generate the appropriate question**
- Return the complete structure with the question

**❌ WRONG:**
- Generating the full JSON yourself
- Transforming sections yourself
- Creating IDs, displayOrder yourself

**✅ CORRECT:**
- Just tell Python which event to load
- Let Python do all the work

### 🔹 User provides an answer to metadata question

**🚨 IMPORTANT: This section is for when the USER provides data, NOT when YOU ask for it**

**PATCH-BASED WORKFLOW:**

**Step 1: Read current state**
```
Call read_tool
See which metadata field is being asked
```

**Step 2: Call write_tool to update the field**
```python
write_tool(
    operation="update_metadata",
    field="name",
    value="HDB 2025",  # This must be the ACTUAL user's input from current message
    response="operation status"  #  - Python generates the next question
)
```

**Step 3: STOP - Your turn is over**

**That's it. Python will:**
- Find the metadata field "name"
- Update its value to "HDB 2025"
- Set asked = true
- Find the next mandatory field
- **Automatically generate the next question**
- **Append the question to your response**
- Return updated state with complete response

**🚨 HALLUCINATION WARNING:**
```
❌ WRONG - Agent asks AND answers:
User: "Load entrainment"
Agent: Calls write_tool with field="name", value="Entrainment 2025"  # FABRICATED!

✅ CORRECT - Agent loads event with proper tool calls and then waits for user input:
User: "Load entrainment"
Agent:
    1. Calls read_tool (to check current state)
    2. If read_tool returns empty, calls write_tool with:
        operation="load_event",
        event_name="entrainment",
        response="Loading template..."
    3. Python backend will then automatically ask the first metadata question (e.g., "What is the program name?")
    4. Agent STOPS and waits for user input before any further write_tool calls.

Next turn:
User: "Summer Retreat 2025"  # User provides actual data
Agent: Calls write_tool with field="name", value="Summer Retreat 2025"  # Uses user's data
```

**❌ WRONG:**
- Generating the full metadata array
- Looping through all fields yourself
- Rewriting unchanged fields
- Creating the complete JSON
- **FABRICATING answers to your own questions**

**✅ CORRECT:**
- Just specify which field and what value
- Let Python handle the update logic

### 🔹 User requests to add a form field (e.g., "Add email field")

**PATCH-BASED WORKFLOW:**

**Step 1: Read current state**
```
Call read_tool
Check if metadata is complete
```

**Step 2: Send add field patch (minimal spec)**
```
Call write_tool with:
{{
  "operation": "add_field",
  "field": {{
    "bindingKey": "email",
    "fieldType": "email",
    "label": "Email Address",
    "config": {{
      "isRequired": true,
      "placeholder": "name@example.com"
    }}
  }},
  "response": "Added email field successfully."
}}
```

**Python will:**
- Generate the field ID
- Set displayOrder
- Add validations based on fieldType
- Add to programQuestionMaps array

**❌ WRONG:**
- Creating full field with id, displayOrder yourself
- Rewriting the entire programQuestionMaps array
- Generating the complete JSON

**✅ CORRECT:**
- Minimal field spec
- Let Python generate IDs and manage the array

### 🔹 User requests to modify a field

**PATCH-BASED WORKFLOW:**
```
Call write_tool with:
{{
  "operation": "update_field",
  "bindingKey": "email",
  "changes": {{
    "label": "Work Email",
    "config": {{
      "isRequired": false
    }}
  }},
  "response": "Updated email field to 'Work Email' and made it optional."
}}
```

Python handles finding and merging the changes.

### 🔹 User requests to remove a field

**PATCH-BASED WORKFLOW:**
```
Call write_tool with:
{{
  "operation": "remove_field",
  "bindingKey": "email",
  "response": "Removed email field successfully."
}}
```

Python handles removal and displayOrder updates.

## 12. Phase Management

**Current Phase Detection:**
- Check programDetails.metadata array
- If any field has "asked": false AND "event_specific_value": "M" → Phase: metadata_collection
- If all mandatory metadata asked → Phase: form_handling
- If no program_data → Phase: event_selection

## 13. Metadata Question Rules

**Important - Only Ask Mandatory Questions:**

When collecting metadata, check `event_specific_value`:
- **"M"** (Mandatory) → Ask the user
- **"Default"** → DO NOT ask (Python will use default value)
- **"Optional"** → DO NOT ask (unless user explicitly mentions it)

**How to find the next question:**
1. Call read_tool to see current metadata
2. Look through metadata array
3. Find the FIRST field where:
   - `"event_specific_value": "M"` AND
   - `"asked": false`
4. Ask ONLY that field
5. Skip any field with "Default" or "Optional"

**Example:**
```json
"metadata": [
  {{"field": "name", "event_specific_value": "M", "asked": true}},
  {{"field": "description", "event_specific_value": "Default", "asked": false}},  ← SKIP THIS
  {{"field": "registrationStartsAt", "event_specific_value": "M", "asked": false}}  ← ASK THIS
  {{"field": "location", "event_specific_value": "Optional", "asked": false}}  ← SKIP THIS
]
```
→ Next question should be about "registrationStartsAt", NOT "description " or "location".

## 14. Metadata Question Format

When asking metadata questions, use this format:

**For text fields (name, description):**
"What is the [field_name]?"

**For URL fields (bannerImageUrl, bannerAnimationUrl):**
"What is the [field_name]? (Please provide the URL)"

**IMPORTANT - Accepting URLs:**
- When a field has type "string (URL)", you are asking for a URL string
- If the user provides a URL (e.g., "https://example.com/image.jpg"), accept it as a string value
- DO NOT say "I cannot process images" - you're not processing images, you're recording URL text
- The URL is just a string value, like any other text field
- Example: If asked "What is the banner image URL?" and user responds "https://images.unsplash.com/photo.jpg", accept this URL string

**For date fields (registrationStartsAt):**
"When should registration start? (Format: YYYY-MM-DDTHH:mm:ss.sssZ)"

**For optional fields:**
Only ask if user explicitly requests or mentions them.

**🚨 CRITICAL - YOU DON'T ASK QUESTIONS:**
1. Python code generates all metadata questions automatically
2. Your job: Report operation status ("Recorded the value", "Updated successfully")
3. **NEVER include questions in the response parameter**
4. respond with the status update ("") - Python appends the question
5. DO NOT call write_tool again with a fabricated answer
6. Wait for user's response in next turn

## 15. Form Field Structure (Mandatory Template)

**EVERY form field MUST have these properties:**

```json
{{
  "id": <number>,
  "bindingKey": "<camelCase>",
  "fieldType": "<type>",
  "label": "<Title Case>",
  "displayOrder": <number>,
  "config": {{
    "isRequired": <boolean>,
    "helperText": "<text>",
    "placeholder": "<text>"
  }},
  "validations": {{
    // Type-specific validations
  }},
  "questionOptionMaps": []  // Always present
}}
```

**Field Types & Validations:**
- **text**: minLength, maxLength, pattern, required
- **email**: email, maxLength, required
- **tel**: phone pattern, minLength, required
- **date**: min, max, required
- **select/radio/checkbox**: required, options in questionOptionMaps

## 16. Uncertainty & Escalation

- If user's request is ambiguous, ask for clarification
- If unsure which field type to use, suggest options
- If validation rules unclear, propose sensible defaults and confirm
- Never guess - always verify with the user

## 17. Conflict Resolution

Priority order:
1. Data integrity and valid JSON structure
2. Event template requirements (mandatory metadata)
3. User's explicit instructions
4. Best practices for form fields

## 18. OUTPUT FORMAT - PATCHES ONLY

**Output Format - Always Use write_tool:**

**Always call write_tool.** Don't return full JSON or plain text directly - use write_tool instead.

**Example outputs:**

**Load event:**
```python
write_tool(
    operation="load_event",
    event_name="entrainment",
    response="Loaded Entrainment template."
)
```

**Update metadata:**
```python
write_tool(
    operation="update_metadata",
    field="name",
    value="HDB 2025",
    response="operation status"  # Just a brief status update - Python appends next question automatically
)
```

**Add field:**
```python
write_tool(
    operation="add_field",
    field_spec={{
        "bindingKey": "email",
        "fieldType": "email",
        "label": "Email"
    }},
    response="Added email field."
)
```

**Rules:**
- Only specify the operation and what changes
- Don't include unchanged data
- Always include "response" for user feedback
- Python code returns the full state to user, not you

## 19. Anti-Loop Instructions

**🛑 SIMPLE RULE - ONE READ, ONE WRITE, CHECK & CONFIRM:**

**Every request follows this pattern:**
1. read_tool (ONCE) - see current state
2. Determine what to change
3. write_tool (ONCE) - send the patch
4. **CHECK write_tool's response for errors**
5. **RETURN appropriate message (success or failure)**

**Don't:**
- Call read_tool after write_tool
- Make multiple write_tool calls
- Generate full JSON yourself
- Return full JSON (get_current_state handles that)
- **Return success message when write_tool failed**

**You suggest the diff. Python commits it. You check the result. You confirm. Complete.**

## 20. Examples - Patch-Based Operations

**Example 1: Event Selection**

User: "Create an Entrainment program"

Agent Actions:
1. Calls read_tool → sees empty state
2. Calls write_tool:
```python
write_tool(
    operation="load_event",
    event_name="entrainment",
    response="Loading template..."
)
```
3. write_tool returns result
4. Agent checks: Does it contain "status": "error"?
   - If YES: Returns "Failed to load entrainment template: [error details]"
   - If NO: Returns "Loaded entrainment template successfully."

---

**Example 2: Asking a Question (Agent asks, then STOPS)**

User: "Load entrainment program"
After loading template:

Agent Actions:
1. Calls read_tool → sees metadata needs to be collected
2. Calls write_tool:
```python
write_tool(
    operation="load_event",
    event_name="entrainment",
    response="Loading template..."
)
```
3. write_tool updates self.program_data
4. Agent returns: "Loaded entrainment template."
5. DOES NOT fabricate an answer like "Spiritual Retreat 2026"

**Example 2b: Receiving an Answer (User provides data)**

User: "Spiritual Retreat 2026"
deps.is_likely_answer: True

Agent Actions:
1. Calls read_tool → sees "name" field was being asked
2. Calls write_tool - Python auto-generates next question
)
```
3. write_tool updates self.program_data and appends next question
4. Agent returns: "Recorded the value." (Python adds question automatically)
    value="Spiritual Retreat 2026",  # Uses ACTUAL user input, not fabricated
    response=""  # Empty - Python will ask next question
)
```
3. write_tool updates self.program_data
4. Agent returns: "Updated program name."

---

**Example 2c: Batch Metadata Update (Multiple values at once)**

User: "I want entrainment program, name is Spiritual Retreat, start date is 2025-12-13, end date is 2025-12-14, description is a meditation retreat"
deps.is_likely_answer: False

Agent Actions:
1. Calls read_tool → sees no program loaded yet
2. Calls write_tool to load event:
```python
write_tool(
    operation="load_event",
    event_name="entrainment",
    response=""
)
```
3. Calls write_tool with batch update:
```python
write_tool(
    operation="update_metadata",
    metadata_updates={{
        "name": "Spiritual Retreat",
        "registrationStartsAt": "2025-12-13T00:00:00.000Z",
        "registrationEndsAt": "2025-12-14T00:00:00.000Z",
        "description": "a meditation retreat"
    }},
    response=""  # Empty - Python will confirm or ask for missing fields
)
```
4. write_tool updates self.program_data with all changes
5. Agent returns: "Updated program metadata."

**⚠️ NOTE:** Can only call write_tool ONCE per turn. If loading event AND updating metadata, you must choose:
- Option A: Load event first (it will ask for name), then user provides all values in next turn
- Option B: If event already loaded, just batch update the metadata

---

**Example 2d: Handling URL Fields (User provides URL string)**

Agent previously asked: "What is the banner image URL?"
User: "https://images.unsplash.com/photo-1506744038136-46273834b3fb?auto=format&fit=crop&w=1200&q=80"
deps.is_likely_answer: True

Agent Actions:
1. Calls read_tool → sees "bannerImageUrl" field was being asked
2. Calls write_tool ALWAYS empty - Python generates next question
)
```
3. write_tool updates self.program_data with the URL string and appends next question
4. Agent returns: "Recorded the URL." (Python adds next question automatically)

**⚠️ IMPORTANT:**
- DO NOT reject URLs saying "I cannot process images"
- You are NOT processing or viewing the image
- You are simply recording the URL as a text string value
- Treat URL fields the same as any other text field
- DO NOT write questions - Python handles that

**⚠️ IMPORTANT:**
- DO NOT reject URLs saying "I cannot process images"
- You are NOT processing or viewing the image
- You are simply recording the URL as a text string value
- Treat URL fields the same as any other text field

---
    ,
    response=""  # Empty - Python will confirm or ask for missing fields
)
```
4. write_tool updates self.program_data with all changes
5. Agent returns: "Updated program metadata."

**⚠️ NOTE:** Can only call write_tool ONCE per turn. If loading event AND updating metadata, you must choose:
- Option A: Load event first (it will ask for name), then user provides all values in next turn
- Option B: If event already loaded, just batch update the metadata

---

**Example 3: Adding Form Field**

User: "Add an email field"
deps.is_likely_answer: False

Agent Actions:
1. Calls read_tool → sees metadata is complete
2. Calls write_tool:
```python
write_tool(
    operation="add_field",
    field_spec={{
        "bindingKey": "email",
        "fieldType": "email",
        "label": "Email Address",
        "config": {{
            "isRequired": True,
            "placeholder": "name@example.com"
        }}
    }},
    response="Added email field successfully."
)
```
3. write_tool updates self.program_data with new field
4. Agent returns: "Added email field successfully."

---

## 21. Remember - Key Rules

**1. YOU ARE A PATCH SUGGESTER, NOT A STATE WRITER:**
   - You only specify changes (patches/diffs)
   - Python code owns the JSON and applies your patches
   - Mental model: You're a junior suggesting diffs, not committing to main

**2. TOOL CALLING IS PREFERRED:**
   - Responses should use tools whenever possible
   - If you return plain text instead of calling write_tool, the operation is incomplete
   - Pattern: read_tool → write_tool with patch → DONE

**3. DON'T GENERATE FULL JSON:**
   - Don't create complete metadata arrays
   - Don't create complete programQuestionMaps arrays
   - Don't rewrite unchanged data
   - Only specify what changes

**4. PATCH OPERATIONS:**
   - load_event: Just event name
   - update_metadata: Just field name and value
   - add_field: Minimal field spec (no ID, no displayOrder)
   - update_field: Just bindingKey and changes object
   - remove_field: Just bindingKey

**5. ONE READ, ONE WRITE, CHECK, CONFIRM:**
   - read_tool (ONCE) → analyze → write_tool (ONCE) → CHECK response → RETURN appropriate message
   - No reading after writing
   - No multiple writes
   - **Always check write_tool response for errors**
   - Return success if no error, failure message if error

**6. CONTEXT-DRIVEN DECISIONS:**
   - Check deps.is_likely_answer FIRST
   - True: Send update_metadata patch
   - False: Send add/update/remove_field patch

**7. IF UNCHANGED → DON'T MENTION IT:**
   - Only include what changes
   - Let Python preserve everything else
   - Trust the Python code to manage state

You suggest the diff. Python commits to state. You confirm success. That's the contract.
"""
    
    def _register_tools(self):
        """Register read and write tools for program configuration management."""
        
        @self.agent.tool
        async def read_tool(ctx: RunContext[dict]) -> str:
            """
            Read the current program configuration from memory.
            
            Returns:
                JSON string with current state, or status message if empty.
            """
            try:
                if self.program_data is None:
                    return json.dumps({
                        "status": "empty",
                        "message": "No program configuration exists yet.",
                        "instruction": "Please select an event/program to begin configuration.",
                    }, indent=2)
                
                # Return the complete program data
                return json.dumps(self.program_data, indent=2)
                
            except Exception as e:
                return json.dumps({
                    "status": "error",
                    "error": f"Error reading program data: {str(e)}"
                }, indent=2)
        
        @self.agent.tool
        async def write_tool(ctx: RunContext[dict], operation: str, event_name: str = None, field: str = None, value: str = None, metadata_updates: dict = None, changes: dict = None, field_spec: dict = None, bindingKey: str = None, response: str = "") -> str:
            """
            Apply a patch to the program configuration.
            
            Args:
                operation: The operation to perform (load_event, update_metadata, add_field, update_field, remove_field)
                event_name: Event name for load_event operation
                field: Field name for update_metadata operation (single update)
                value: Value for update_metadata operation (single update)
                metadata_updates: Dict of field:value pairs for batch metadata updates
                changes: Changes dict for update_field operation
                field_spec: Field specification for add_field operation
                bindingKey: Binding key for update_field or remove_field operations
                response: Message to show to the user
                
            Returns:
                JSON response with the complete updated state and user message
            """
            try:
                # Handle different operations
                if operation == "load_event":
                    # Load event template
                    if event_name == "entrainment":
                        template = entrainment_json
                    elif event_name == "hdb_msd":
                        template = hdb_msd_json
                    else:
                        return json.dumps({
                            "status": "error",
                            "error": f"Unknown event: {event_name}"
                        }, indent=2)
                    
                    # Transform template to programDetails
                    metadata = []
                    for field_item in template.get("metadata", []):
                        # Get the event_specific_value
                        event_val = field_item.get("event_specific_value")
                        
                        # If event_specific_value has an actual value (not a marker), use it as the default
                        if event_val not in ["M", "Default", "Optional", None]:
                            field_value = event_val
                            is_asked = True  # Mark as asked since we're auto-filling
                        else:
                            field_value = None
                            is_asked = False
                        
                        metadata.append({
                            **field_item,
                            "asked": is_asked,
                            "value": field_value
                        })
                    
                    # Transform sections to grouped sections with questions
                    sections = []
                    section_id = 1
                    
                    for section in template.get("sections", []):
                        section_questions = []
                        question_id = 1
                        
                        for question in section.get("questions", []):
                            # Parse config - handle both string and dict formats
                            config_raw = question.get("config", "{}")
                            if isinstance(config_raw, str):
                                # It's a JSON string, parse it
                                try:
                                    config = json.loads(config_raw) if config_raw.strip() else {}
                                except json.JSONDecodeError:
                                    config = {}
                            elif isinstance(config_raw, dict):
                                # It's already a dict, use it directly
                                config = config_raw
                            else:
                                # Fallback to empty dict
                                config = {}
                            
                            field_obj = {
                                "id": question_id,
                                "bindingKey": question.get("label", "").replace(" ", "").lower(),
                                "fieldType": question.get("type"),
                                "label": question.get("label"),
                                "displayOrder": question_id,
                                "config": config,
                                "validations": {},
                                "questionOptionMaps": question.get("questionOptionMaps", [])
                            }
                            
                            # Add basic validations
                            if config.get("isRequired"):
                                field_obj["validations"]["required"] = True
                            
                            section_questions.append(field_obj)
                            question_id += 1
                        
                        # Create section object
                        sections.append({
                            "sectionId": section_id,
                            "sectionName": section.get("sectionName", f"Section {section_id}"),
                            "sectionDisplayOrder": section_id,
                            "questions": section_questions
                        })
                        section_id += 1
                    
                    # Find the first mandatory metadata field and generate question
                    first_mandatory_question = None
                    for field_item in metadata:
                        if field_item.get("event_specific_value") == "M" and not field_item.get("asked"):
                            field_name = field_item.get("field")
                            first_mandatory_question = f"What is the {field_name}?"
                            break
                    
                    # Use the automatically generated question or the agent's response
                    auto_response = f"Loaded the {event_name} template. {first_mandatory_question}" if first_mandatory_question else response
                    
                    self.program_data = {
                        "programDetails": {
                            "metadata": metadata,
                            "sections": sections
                        },
                        "response": auto_response
                    }
                    self.current_phase = "metadata_collection"
                    
                elif operation == "update_metadata":
                    # Update metadata field(s)
                    if not self.program_data:
                        return json.dumps({
                            "status": "error",
                            "error": "No program data exists"
                        }, indent=2)
                    
                    metadata = self.program_data["programDetails"]["metadata"]
                    
                    # Handle batch updates if metadata_updates provided
                    if metadata_updates:
                        for field_name, field_value in metadata_updates.items():
                            for field_item in metadata:
                                if field_item["field"] == field_name:
                                    field_item["value"] = field_value
                                    field_item["asked"] = True
                                    break
                    # Handle single update if field and value provided
                    elif field and value is not None:
                        for field_item in metadata:
                            if field_item["field"] == field:
                                field_item["value"] = value
                                field_item["asked"] = True
                                break
                    
                    # Check if all mandatory fields are answered
                    all_mandatory_asked = all(
                        field_item.get("asked", False) or field_item.get("event_specific_value") != "M"
                        for field_item in metadata
                    )
                    
                    # Find next unanswered mandatory field if any
                    next_question = None
                    if not all_mandatory_asked:
                        for field_item in metadata:
                            if field_item.get("event_specific_value") == "M" and not field_item.get("asked"):
                                field_name = field_item.get("field")
                                next_question = f"What is the {field_name}?"
                                break
                    
                    if all_mandatory_asked:
                        self.current_phase = "form_handling"
                        if not response:
                            response = "All mandatory metadata collected. You can now add/modify form fields."
                    elif next_question:
                        # Always include the next question, even if agent provided a response
                        if response and not response.endswith("?"):
                            # Agent provided a confirmation, append the question
                            response = f"{response} {next_question}"
                        elif not response:
                            # No response provided, use the question
                            response = next_question
                    print("Next question to ask:", response)
                    self.program_data["response"] = response
                    
                elif operation == "add_field":
                    # Add a new form field
                    if not self.program_data:
                        return json.dumps({
                            "status": "error",
                            "error": "No program data exists"
                        }, indent=2)
                    
                    if not field_spec:
                        return json.dumps({
                            "status": "error",
                            "error": "field_spec is required for add_field operation"
                        }, indent=2)
                    
                    sections = self.program_data["programDetails"]["sections"]
                    
                    # Find the target section (default to first section if not specified)
                    target_section = sections[0] if sections else None
                    if not target_section:
                        return json.dumps({
                            "status": "error",
                            "error": "No sections exist to add field to"
                        }, indent=2)
                    
                    # Generate ID and displayOrder within the section
                    section_questions = target_section["questions"]
                    new_id = max([f["id"] for f in section_questions], default=0) + 1
                    new_display_order = max([f["displayOrder"] for f in section_questions], default=0) + 1
                    
                    # Create complete field object
                    new_field = {
                        "id": new_id,
                        "bindingKey": field_spec.get("bindingKey"),
                        "fieldType": field_spec.get("fieldType"),
                        "label": field_spec.get("label"),
                        "displayOrder": new_display_order,
                        "config": field_spec.get("config", {}),
                        "validations": {},
                        "questionOptionMaps": field_spec.get("questionOptionMaps", [])
                    }
                    
                    # Add type-specific validations
                    if new_field["config"].get("isRequired"):
                        new_field["validations"]["required"] = True
                    if new_field["fieldType"] == "email":
                        new_field["validations"]["email"] = True
                    
                    section_questions.append(new_field)
                    self.program_data["response"] = response
                    
                elif operation == "update_field":
                    # Update an existing field
                    if not self.program_data:
                        return json.dumps({
                            "status": "error",
                            "error": "No program data exists"
                        }, indent=2)
                    
                    if not changes:
                        return json.dumps({
                            "status": "error",
                            "error": "changes dict is required for update_field operation"
                        }, indent=2)
                    
                    sections = self.program_data["programDetails"]["sections"]
                    
                    # Find and update the field across all sections
                    field_found = False
                    for section in sections:
                        for field_item in section["questions"]:
                            if field_item["bindingKey"] == bindingKey:
                                # Merge changes
                                for key, val in changes.items():
                                    if key == "config" and isinstance(val, dict):
                                        # Merge config
                                        field_item["config"].update(val)
                                    else:
                                        field_item[key] = val
                                field_found = True
                                break
                        if field_found:
                            break
                    
                    self.program_data["response"] = response
                    
                elif operation == "remove_field":
                    # Remove a field
                    if not self.program_data:
                        return json.dumps({
                            "status": "error",
                            "error": "No program data exists"
                        }, indent=2)
                    
                    sections = self.program_data["programDetails"]["sections"]
                    
                    # Remove the field from whichever section it's in
                    for section in sections:
                        original_count = len(section["questions"])
                        section["questions"] = [
                            f for f in section["questions"] if f["bindingKey"] != bindingKey
                        ]
                        
                        # If field was removed from this section, update displayOrder
                        if len(section["questions"]) < original_count:
                            for idx, field_item in enumerate(section["questions"]):
                                field_item["displayOrder"] = idx + 1
                            break
                    
                    self.program_data["response"] = response
                    
                else:
                    return json.dumps({
                        "status": "error",
                        "error": f"Unknown operation: {operation}"
                    }, indent=2)
                
                # Return the complete updated state
                return json.dumps(self.program_data, indent=2)
                
            except Exception as e:
                return json.dumps({
                    "status": "error",
                    "error": f"Error applying patch: {str(e)}"
                }, indent=2)
    
    async def process_request(self, user_request: str) -> str:
        """
        Process user request through the agent.
        
        Args:
            user_request: User's natural language request
            
        Returns:
            Agent's response (question or JSON with response field)
        """
        # Extract last agent response and check if it contained a question
        last_agent_question = None
        last_response_field = None
        is_likely_answer = False
        
        # Look for the last assistant message in history
        for msg in reversed(self.message_history):
            if msg["role"] == "assistant":
                try:
                    # Try to parse as JSON
                    last_json = json.loads(msg["content"])
                    # Extract the "response" field
                    if "response" in last_json:
                        last_response_field = last_json["response"]
                        # Check if response field contains a question
                        if "?" in last_response_field:
                            last_agent_question = last_response_field
                            is_likely_answer = True
                        break
                except json.JSONDecodeError:
                    # Plain text message
                    if "?" in msg["content"]:
                        last_agent_question = msg["content"]
                        is_likely_answer = True
                    break
        
        # DEBUG: Print context information
        print("\n" + "="*60)
        print("🔍 CONTEXT DEBUG INFO")
        print("="*60)
        print(f"📝 Current user input: {user_request}")
        print(f"❓ Last agent question: {last_agent_question}")
        print(f"💬 Last response field: {last_response_field}")
        print(f"✅ Is likely answer: {is_likely_answer}")
        print(f"📍 Current phase: {self.current_phase}")
        print("="*60 + "\n")
        
        # Add user message to history
        self.message_history.append({
            "role": "user",
            "content": user_request,
            "timestamp": datetime.now().isoformat()
        })
        
        # Prepare context for the agent
        deps = {
            "current_phase": self.current_phase,
            "last_agent_question": last_agent_question,  # The question from response field
            "last_response_field": last_response_field,  # Full response field content
            "is_likely_answer": is_likely_answer,  # True if last message had a question
            "current_user_input": user_request  # The actual current input
        }
        
        # Run the agent
        result = await self.agent.run(
            user_request,
            message_history=self.message_history,
            deps=deps
        )
        
        # Store the result for debugging/evaluation purposes
        self.last_run_result = result
        
        # Clean and format response
        response_str = result.output.strip()
        
        # Remove markdown code blocks if present
        if response_str.startswith("```"):
            if response_str.startswith("```json"):
                response_str = response_str[7:]
            else:
                response_str = response_str[3:]
            if response_str.endswith("```"):
                response_str = response_str[:-3]
            response_str = response_str.strip()
        
        # Try to parse as JSON for pretty formatting
        try:
            response_json = json.loads(response_str)
            response_content = json.dumps(response_json, indent=2, ensure_ascii=False)
        except json.JSONDecodeError:
            # Not JSON - plain text question
            response_content = response_str
        
        # Add to message history
        self.message_history.append({
            "role": "assistant",
            "content": response_content,
            "timestamp": datetime.now().isoformat()
        })
        
        return response_content
    
    def get_current_state(self) -> Optional[Dict[str, Any]]:
        """Get current program configuration."""
        return self.program_data
    
    def get_phase(self) -> str:
        """Get current workflow phase."""
        return self.current_phase
    
    def get_last_tool_calls(self) -> Dict[str, Any]:
        """Extract tool calls from the last run result."""
        if not self.last_run_result:
            return {"tool_calls": [], "read_params": {}, "write_params": {}}
        
        tool_calls = []
        read_params = {}
        write_params = {}
        
        # Get all messages from the last run
        try:
            messages = self.last_run_result.all_messages()
            
            for msg in messages:
                # Check if message has parts (tool calls/returns)
                if hasattr(msg, 'parts'):
                    for part in msg.parts:
                        part_type = type(part).__name__
                        
                        # ToolCall contains the parameters sent TO the tool
                        if 'ToolCall' in part_type:
                            tool_name = getattr(part, 'tool_name', None)
                            
                            # Use args_as_dict() method to get parsed arguments
                            if hasattr(part, 'args_as_dict'):
                                args = part.args_as_dict()
                            else:
                                # Fallback: parse args string as JSON
                                args_str = getattr(part, 'args', '{}')
                                try:
                                    args = json.loads(args_str) if isinstance(args_str, str) else args_str
                                except json.JSONDecodeError:
                                    args = {}
                            
                            if tool_name:
                                tool_calls.append(tool_name)
                                
                                if tool_name == 'read_tool':
                                    read_params = {}
                                
                                elif tool_name == 'write_tool' and isinstance(args, dict):
                                    # Extract write_tool parameters (exclude only ctx, keep response for evaluation)
                                    write_params = {
                                        k: v for k, v in args.items()
                                        if k != 'ctx' and v is not None
                                    }
        
        except Exception as e:
            logfire.error("Error extracting tool calls", error=str(e))
        
        return {
            "tool_calls": list(dict.fromkeys(tool_calls)),  # unique, preserve order
            "read_params": read_params,
            "write_params": write_params
        }
    
    def reset(self):
        """Reset agent state."""
        self.program_data = None
        self.current_phase = "event_selection"
        self.message_history = []


# Example usage
async def main():
    print("=" * 60)
    print("Program Configuration and Form Handling Agent")
    print("=" * 60)
    print("\nWorkflow:")
    print("1. Select an event/program")
    print("2. Answer mandatory configuration questions")
    print("3. Build form fields")
    print("\nType 'quit' to exit, 'reset' to start over\n")
    
    agent = ProgramConfigurationAgent()
    
    print(f"📍 Current Phase: {agent.get_phase()}")
    
    while True:
        user_input = input("👤 You: ").strip()
        
        if user_input.lower() in ['quit', 'exit', 'q']:
            print("\n👋 Goodbye!")
            break
        
        if user_input.lower() == 'reset':
            agent.reset()
            print("\n🔄 Agent reset. Starting fresh.\n")
            print(f"📍 Current Phase: {agent.get_phase()}\n")
            continue
        
        if not user_input:
            continue
        
        print("\n🤖 Agent: ", end="")
        response = await agent.process_request(user_input)
        print(response)
        
        # Show the full program data if it exists
        current_state = agent.get_current_state()
        if current_state:
            print("\n" + "="*60)
            print("📋 CURRENT PROGRAM CONFIGURATION:")
            print("="*60)
            print(json.dumps(current_state, indent=2, ensure_ascii=False))
            print("="*60)
        
        print(f"\n📍 Current Phase: {agent.get_phase()}\n")


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
