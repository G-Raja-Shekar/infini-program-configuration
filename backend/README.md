# Program Configuration Assistant

A two-section Pydantic AI agent for program configuration and form management.

## Overview

This agent guides users through:
1. **Section 1: Program Configuration** - Collect program details by asking questions from `hdb.json`
2. **Section 2: Form Configuration** - Modify form fields, validations, and structure in `sampleUIData.json`

## Architecture

### Files Structure
```
├── sample_agent.py              # Main agent implementation
├── hdb.json                      # Questions source for Section 1
├── sampleUIData.json            # Form structure for Section 2
├── output_schema_template.json  # Output format template
├── test_agent.py                # Test script
└── README.md                    # This file
```

## Implementation Details

### Section 1: Program Configuration

**Purpose**: Ask questions from `hdb.json` and collect structured program details.

**Tools Available**:

1. **`get_next_question()`**
   - Fetches next unanswered question from hdb.json
   - Handles question dependencies (depends_on)
   - Returns question details with type, options, validation info
   - Returns completion status when all questions answered

2. **`select_program(program_key: str)`**
   - Selects a program (e.g., 'HDB', 'MSP')
   - Initializes Section 1 workflow
   - Resets answer tracking

3. **`update_program_details(question_id: str, field: str, value: str)`**
   - Saves user answers to program_details dictionary
   - Tracks answers by question_id
   - Updates output schema format

**Workflow**:
```
User → Select Program → Loop:
  - Get next question
  - Present to user
  - Collect answer
  - Update program details
→ Section 1 Complete
```

### Section 2: Form Configuration

**Purpose**: Modify form structure in `sampleUIData.json` (add/update fields, validations).

**Tools Available**:

1. **`switch_to_section2()`**
   - Activates Section 2 mode
   - Reports current form field count

2. **`show_form_structure()`**
   - Displays current form fields with:
     - ID, label, type, bindingKey
     - Required status, display order
   - Returns structured JSON summary

3. **`update_field(field_id: int, property_path: str, new_value: Any)`**
   - Updates existing field properties
   - Supports nested paths (e.g., 'question.label', 'question.config.isRequired')
   - Saves changes to sampleUIData.json
   
   Examples:
   ```python
   update_field(1, "question.label", "Full Name")
   update_field(2, "question.config.isRequired", True)
   update_field(3, "question.config.validations.minLength", 5)
   ```

4. **`add_field(field_type: str, label: str, binding_key: str, required: bool)`**
   - Adds new field to form
   - Uses templates from output_schema_template.json
   - Supported types: text, email, tel, date, select, radio, checkbox, textarea
   - Auto-generates IDs and updates hash maps
   
   Example:
   ```python
   add_field("email", "Contact Email", "contactEmail", required=True)
   ```

**Workflow**:
```
User → Switch to Section 2 → Available Actions:
  - View form structure
  - Update field properties
  - Add new fields
  - Modify validations
→ Changes saved to sampleUIData.json
```

## Data Flow

### Section 1 Data Flow
```
hdb.json (questions)
    ↓
[get_next_question tool]
    ↓
User answers
    ↓
[update_program_details tool]
    ↓
program_details dict
    ↓
program_config_output.json (saved)
```

### Section 2 Data Flow
```
sampleUIData.json (form structure)
    ↓
[show_form_structure tool] → Display current fields
    ↓
User requests changes
    ↓
[update_field / add_field tools]
    ↓
Modified sampleUIData.json
    ↓
Saved to disk (auto-save)
```

## Question Types Supported (Section 1)

| Type | Description | Example |
|------|-------------|---------|
| text | Free text input | Program name |
| number | Numeric input | Participant count |
| date | Date in YYYY-MM-DD format | Start date |
| dropdown | Single selection from list | Frequency |
| radio | Single choice (like dropdown) | Yes/No |
| multiselect | Multiple selections | Categories |
| file | File upload/path | Document upload |

## Field Types Supported (Section 2)

| Type | Description | Validation Options |
|------|-------------|-------------------|
| text | Single-line text | minLength, maxLength, pattern |
| textarea | Multi-line text | minLength, maxLength |
| email | Email input | format, pattern |
| tel | Phone number | pattern |
| date | Date picker | min, max |
| select | Dropdown | options list |
| radio | Radio buttons | options list |
| checkbox | Multiple checkboxes | options list |

## Installation

```bash
# Install dependencies
pip install pydantic-ai logfire python-dotenv

# Set up environment variables (create .env file)
GOOGLE_API_KEY=your_api_key_here
```

## Usage

### Interactive Mode

```python
from sample_agent import ProgramConfigurationAgent
import asyncio

async def main():
    agent = ProgramConfigurationAgent()
    
    # Example conversation
    response = await agent.run("Show me available programs")
    print(response)
    
    response = await agent.run("Configure HDB program")
    print(response)
    
    # Agent will guide through questions...

asyncio.run(main())
```

### Test Script

```bash
python test_agent.py
```

## API Reference

### Class: `ProgramConfigurationAgent`

#### Attributes
- `config_data`: Loaded hdb.json content
- `output_schema`: Loaded output_schema_template.json
- `ui_data`: Loaded sampleUIData.json
- `current_section`: Current workflow section (1 or 2)
- `current_program`: Selected program key
- `user_answers`: Dictionary of question_id → answer
- `program_details`: Dictionary of field → value for output

#### Methods

**`__init__()`**
Initialize agent, load all JSON files, register tools.

**`run(user_input: str) -> str`**
Process user input and return agent response.

**`_save_ui_data()`**
Save modified form structure to sampleUIData.json.

**`_save_program_details()`**
Save program configuration to program_config_output.json.

## Example Conversations

### Section 1: Program Configuration

```
User: Hello!
Agent: Hi! I can help you configure programs. Available programs: HDB, MSP. Which would you like to configure?

User: HDB program
Agent: [uses select_program('HDB')] Great! Starting HDB configuration...

Agent: [uses get_next_question()] Question 1 of 7: What is the program name?
User: Home Digital Bundle

Agent: [uses update_program_details('hdb_program_name', 'name', 'Home Digital Bundle')]
Agent: [uses get_next_question()] Question 2 of 7: What is the start date? (YYYY-MM-DD)
User: 2024-01-01
...
```

### Section 2: Form Configuration

```
User: Switch to section 2
Agent: [uses switch_to_section2()] Switched to Section 2. Current form has 8 fields.

User: Show me the form structure
Agent: [uses show_form_structure()]
{
  "fields": [
    {"id": 1, "label": "First Name", "type": "text", ...},
    {"id": 2, "label": "Email", "type": "email", ...}
  ]
}

User: Change field 1 label to "Full Name"
Agent: [uses update_field(1, "question.label", "Full Name")]
Updated field 1: question.label = Full Name ✅

User: Add a phone number field
Agent: [uses add_field("tel", "Phone Number", "phoneNumber", True)]
Added new tel field: 'Phone Number' with binding key 'phoneNumber' ✅
```

## Output Files

### `program_config_output.json`
Generated after Section 1 completion:
```json
{
  "programConfiguration": {
    "programDetails": {
      "section1": {
        "name": "Home Digital Bundle",
        "startDate": "2024-01-01",
        "endDate": "2024-12-31",
        ...
      }
    }
  },
  "metadata": {
    "program_key": "HDB",
    "completed_at": "2024-01-15T10:30:00"
  }
}
```

### Modified `sampleUIData.json`
Updated with field changes from Section 2.

## Validation Features

### Section 1 Validations
- Question type validation (text, number, date, etc.)
- Required field checks
- Dependency checking (depends_on logic)
- Option validation for dropdown/multiselect

### Section 2 Validations
- Field type templates from schema
- Property path validation
- Binding key uniqueness
- Hash map consistency

## Error Handling

The agent handles:
- Missing JSON files (graceful fallback)
- Invalid question IDs
- Non-existent field IDs
- Invalid property paths
- Unknown field types

## Future Enhancements

- [ ] Section 3: Form Preview (display final form)
- [ ] Validation rules engine
- [ ] Conditional field display
- [ ] Export to multiple formats
- [ ] UI integration hooks
- [ ] Undo/redo for Section 2 changes

## Technical Notes

### Why Two Sections?

1. **Section 1** collects business logic (program details) - structured Q&A
2. **Section 2** manages UI presentation (form fields) - flexible editing
3. Separation allows independent modification of content vs. presentation

### Tool Design Principles

- **Section 1 tools**: Linear, question-driven, state-tracked
- **Section 2 tools**: Non-linear, CRUD operations, immediate persistence
- All tools return JSON or descriptive strings for LLM understanding

### State Management

- Section 1: Sequential (question index, dependencies)
- Section 2: Stateless (direct mutations on data structure)
- Both: Auto-save on modifications

## Troubleshooting

**Q: Agent doesn't recognize program**
A: Check `hdb.json` has program key in `events` object

**Q: Field update fails**
A: Verify field_id exists using `show_form_structure()` first

**Q: New field not appearing**
A: Ensure field_type matches templates in output_schema_template.json

**Q: Dependencies not working**
A: Check depends_on format in hdb.json questions

## License

MIT
