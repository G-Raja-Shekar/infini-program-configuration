# New Program Configuration Agent - Architecture & Usage

## 📋 Overview

**File**: `new_program_agent.py`

A comprehensive agent that handles program configuration and form building using a structured workflow with mandatory tool usage for all operations.

## 🎯 Key Features

### ✅ Tool-First Architecture
- **Every operation uses tools** - no direct JSON manipulation
- `read_tool`: Reads current program state from memory
- `write_tool`: Writes updated program configuration to memory
- Pattern: `read_tool → analyze → modify → write_tool → respond`

### ✅ Three-Phase Workflow

1. **Event Selection Phase**
   - Lists available events (Entrainment, HDB_MSD, Infinipath, My_Z_Axis, TAT)
   - User selects an event
   - Agent initializes JSON from event template

2. **Metadata Collection Phase**
   - Agent asks questions for mandatory metadata fields (marked with "M")
   - One question at a time
   - Updates "asked" flag for each answered field
   - Automatically transitions to next phase when complete

3. **Form Handling Phase**
   - Add/modify/remove form fields
   - Complete field structure with validations
   - Maintains proper JSON format

### ✅ Smart Context Management
- Loads all event templates from `program-context/` directory
- Tracks current phase automatically
- Uses metadata "asked" flag to track progress
- Differentiates between configuration questions and field operations

## 🔧 Architecture

### Class: `ProgramConfigurationAgent`

#### Attributes:
- `program_data`: In-memory program configuration
- `event_context`: Selected event template
- `current_phase`: Current workflow phase
- `available_events`: Dict of all loaded event templates
- `message_history`: Conversation history

#### Key Methods:

```python
async def process_request(user_request: str) -> str
```
Main entry point - processes user requests through the agent

```python
def get_current_state() -> Optional[Dict[str, Any]]
```
Returns current program configuration

```python
def get_phase() -> str
```
Returns current workflow phase

```python
def reset()
```
Resets agent to initial state

### Tools:

#### `read_tool`
**Purpose**: Read current program configuration from memory

**Returns**:
- If empty: Status message with available events
- If exists: Complete JSON with programDetails

**When to use**:
- Start of every operation
- Before asking next metadata question
- Before modifying form fields

#### `write_tool`
**Purpose**: Write updated configuration to memory

**Parameters**:
- `updated_json`: Complete JSON string with all changes

**Returns**:
- Success confirmation with phase and field count
- Error message if JSON invalid

**When to use**:
- After user answers metadata question
- After adding/modifying/removing fields
- After initializing from event template

## 📝 System Prompt Design

Follows **system_prompt_guidelines.md** structure:

1. **Identity**: Clear role as Program Configuration Agent
2. **Goals**: Specific objectives for each phase
3. **Capabilities**: Detailed list of what agent can do
4. **Boundaries**: Explicit restrictions
5. **Safety Rules**: Data integrity and tool usage rules
6. **Behavior & Tone**: Professional, methodical, clear
7. **Reasoning Style**: Step-by-step workflows for each scenario
8. **Formatting Rules**: Different outputs for questions vs operations
9. **Tools Documentation**: When and how to use each tool
10. **Workflows**: Complete examples for common tasks
11. **Phase Management**: Auto-detection and transitions
12. **Output Format**: Strict rules for JSON structure
13. **Anti-Loop Instructions**: Prevents infinite tool calls
14. **Examples**: Concrete scenarios with exact agent actions

## 🚀 Usage Example

```python
# Initialize agent
agent = ProgramConfigurationAgent()

# Event Selection
response = await agent.process_request("Create an Entrainment program")
# Agent calls read_tool → initializes JSON → calls write_tool → asks first question

# Answer metadata question
response = await agent.process_request("Spiritual Retreat 2026")
# Agent calls read_tool → updates name field → calls write_tool → asks next question

# Another metadata answer
response = await agent.process_request("2025-09-21T06:00:00.000Z")
# Agent calls read_tool → updates registrationStartsAt → calls write_tool → asks next or completes

# Add form field (after metadata complete)
response = await agent.process_request("Add an email field")
# Agent calls read_tool → creates field object → calls write_tool → returns success

# Check current state
state = agent.get_current_state()
phase = agent.get_phase()
```

## 🔄 Workflow Details

### Phase 1: Event Selection

**User Action**: "Create Entrainment program"

**Agent Steps**:
1. Calls `read_tool` → gets "empty" status
2. Loads entrainment.json template
3. Creates initial JSON structure:
   ```json
   {
     "programDetails": {
       "metadata": [
         {"field": "name", "event_specific_value": "M", "asked": false},
         {"field": "registrationStartsAt", "event_specific_value": "M", "asked": false}
       ],
       "programQuestionMaps": []
     }
   }
   ```
4. Calls `write_tool` with initialized JSON
5. Returns plain text: "What is the program name? (Example: HDB/MSD 2025-26)"

### Phase 2: Metadata Collection

**User Action**: "Spiritual Retreat 2026"

**Agent Steps**:
1. Calls `read_tool` → gets current JSON
2. Identifies this answers the "name" field
3. Updates:
   ```json
   {"field": "name", "value": "Spiritual Retreat 2026", "asked": true}
   ```
4. Calls `write_tool` with updated JSON
5. Finds next unanswered mandatory field
6. Returns JSON with response:
   ```json
   {
     "programDetails": {...},
     "response": "I've recorded the program name. When should registration start?"
   }
   ```

**Continues until all mandatory metadata collected**

### Phase 3: Form Handling

**User Action**: "Add email field"

**Agent Steps**:
1. Calls `read_tool` → gets current JSON
2. Checks metadata collection is complete
3. Creates complete field object:
   ```json
   {
     "id": 1,
     "bindingKey": "email",
     "fieldType": "email",
     "label": "Email",
     "displayOrder": 1,
     "config": {
       "isRequired": true,
       "helperText": "Enter a valid email address",
       "placeholder": "name@example.com"
     },
     "validations": {
       "required": true,
       "email": true,
       "maxLength": 100
     },
     "questionOptionMaps": []
   }
   ```
4. Adds to programQuestionMaps array
5. Calls `write_tool` with updated JSON
6. Returns JSON with response: "Added email field successfully"

## ✨ Key Differentiators from Previous Version

### 1. **Mandatory Tool Usage**
- Previous: Agent could bypass tools and return direct JSON
- New: EVERY operation goes through read_tool/write_tool
- System prompt emphasizes tool-first pattern

### 2. **Phase-Based Workflow**
- Previous: Mixed question-asking and field handling
- New: Clear phases with automatic transitions
- Agent knows when to ask questions vs handle fields

### 3. **Output Format Control**
- Previous: Inconsistent output (sometimes questions, sometimes JSON)
- New: 
  - Questions → Plain text only
  - Operations → JSON with "response" field
  - Clear rules in system prompt

### 4. **Context-Aware**
- Previous: Generic form handler
- New: Event-specific with template loading
- Understands metadata vs form fields

### 5. **Anti-Loop Protection**
- Explicit instructions to prevent infinite read_tool calls
- Clear pattern: read once → modify → write once → done

### 6. **Following Guidelines**
- Based on `system_prompt_guidelines.md`
- Structured with all 20 recommended sections
- Examples, workflows, and safety rules

## 📊 Comparison with previous_prompt.py

| Aspect | previous_prompt.py | new_program_agent.py |
|--------|-------------------|---------------------|
| **Tool Usage** | ✅ Always uses tools | ✅ Always uses tools |
| **Workflow** | Simple form building | Multi-phase configuration |
| **Context** | No event templates | Event-specific templates |
| **Metadata** | N/A | Structured collection |
| **Output** | Direct JSON | JSON + response field |
| **Phase Management** | Single phase | 3 phases with auto-transition |
| **System Prompt** | Good structure | Comprehensive (20 sections) |
| **Field Types** | Standard | Event-specific |

## 🎯 Usage Commands

### Run the agent:
```bash
python new_program_agent.py
```

### Test workflow:
1. "Create Entrainment program"
2. "Spiritual Retreat 2026" (answer name)
3. "2025-09-21T06:00:00.000Z" (answer registration start)
4. "Add email field" (form handling)
5. "Add a phone number field"
6. "Modify email to be optional"

### Reset:
Type `reset` to start over

### Exit:
Type `quit` or `exit`

## 🔒 Safety & Validation

- JSON validation before writing
- Phase checking before operations
- Mandatory metadata enforcement
- Tool usage verification
- Data integrity preservation

## 📁 File Structure

```
backend/
├── new_program_agent.py          # Main agent file
├── program-context/               # Event templates
│   ├── entrainment.json
│   ├── hdb_msd.json
│   ├── infinipath.json
│   ├── my_z_axis.json
│   └── tat.json
└── system_prompt_guidelines.md   # Prompt design reference
```

## 🎓 Learning from previous_prompt.py

What we kept:
- ✅ read_tool/write_tool pattern
- ✅ In-memory JSON management
- ✅ Clean tool registration
- ✅ Message history tracking
- ✅ Output formatting logic

What we enhanced:
- ✨ Multi-phase workflow
- ✨ Event template integration
- ✨ Metadata collection system
- ✨ Comprehensive system prompt
- ✨ Phase-aware responses
- ✨ Anti-loop safeguards

## 🚦 Next Steps

1. Test with all event types
2. Verify metadata collection workflow
3. Test form field CRUD operations
4. Validate JSON output format
5. Check phase transitions
6. Test reset functionality

## 📞 Support

For issues or questions, check:
- System prompt: Lines 76-538 in new_program_agent.py
- Tool definitions: Lines 540-617
- Process request: Lines 619-670
