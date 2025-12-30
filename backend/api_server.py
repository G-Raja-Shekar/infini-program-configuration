from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import json
from typing import Optional
import uvicorn
from program_configuration import ProgramConfigurationAgent
import os
import shutil

app = FastAPI(title="Program Configuration Agent API")

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global agent instance
agent = ProgramConfigurationAgent()

# Serve static files for uploaded images
UPLOADS_DIR = os.path.join(os.path.dirname(__file__), 'uploads')
IMAGES_DIR = os.path.join(UPLOADS_DIR, 'images')
os.makedirs(IMAGES_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOADS_DIR), name="uploads")

class ChatRequest(BaseModel):
    message: str

class ChatResponse(BaseModel):
    formData: Optional[dict] = None
    error: Optional[str] = None
    conversationHistory: Optional[list] = None

@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """
    Process user message and return updated form configuration
    """
    try:
        # Process the request through the agent
        response = await agent.process_request(request.message)
        
        # Parse the response as JSON
        try:
            response_data = json.loads(response)
            print(f"Parsed response data: {response_data}")
            
            # Get the current program state
            program_state = agent.get_current_state()
            
            return ChatResponse(
                formData=program_state,
                conversationHistory=agent.message_history
            )
        except json.JSONDecodeError:
            # If response is not JSON, return current state with the response message
            program_state = agent.get_current_state()
            return ChatResponse(
                formData=program_state,
                conversationHistory=agent.message_history
            )
            
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/form")
async def get_form():
    """
    Get current form state
    """
    try:
        form_state = agent.get_current_state()
        if form_state is None:
            return {"programDetails": {"metadata": [], "programQuestionMaps": []}}
        return form_state
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/conversation")
async def get_conversation():
    """
    Get conversation history
    """
    try:
        return {"conversationHistory": agent.message_history}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/reset")
async def reset_form():
    """
    Reset the form and conversation
    """
    try:
        agent.reset()
        return {"message": "Form reset successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/upload/image")
async def upload_image(file: UploadFile = File(...)):
    """
    Upload an image or animation (video) and return its file path
    """
    file_location = os.path.join(IMAGES_DIR, file.filename)
    with open(file_location, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    rel_path = f"uploads/images/{file.filename}"
    return {"path": rel_path}

if __name__ == '__main__':
    print("\n" + "="*50)
    print("🚀 Program Configuration Agent API Server")
    print("="*50)
    print("\n📡 Endpoints:")
    print("  POST /api/chat         - Send message to agent")
    print("  GET  /api/form         - Get current program state")
    print("  GET  /api/conversation - Get conversation history")
    print("  POST /api/reset        - Reset program")
    print("  POST /upload/image     - Upload generic image")
    print("\n📚 API Docs: http://localhost:8000/docs")
    print("🌐 Server: http://localhost:8000")
    print("="*50 + "\n")
    
    uvicorn.run(app, host="0.0.0.0", port=8000)
