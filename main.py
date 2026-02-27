import os
import io
import json
import base64
import zlib
import urllib.parse
import httpx
import xml.etree.ElementTree as ET
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from google.cloud import storage

app = FastAPI()

# Configuration
BUCKET_NAME = os.getenv("BUCKET_NAME")
PROJECT_ID = os.getenv("GCP_PROJECT") 
LOCATION = "europe-west2"
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")

# Create storage client
storage_client = storage.Client()

# Ensure templates directory exists
os.makedirs("templates", exist_ok=True)
app.mount("/static", StaticFiles(directory="templates"), name="static")

@app.get("/", response_class=HTMLResponse)
async def read_root():
    with open("templates/index.html", "r") as f:
        return f.read()

@app.post("/api/chat")
async def chat(request: Request):
    if not GOOGLE_API_KEY:
        return JSONResponse({"error": "GOOGLE_API_KEY not configured"}, status_code=500)
    
    body = await request.json()
    user_prompt = body.get("message")
    
    # System Instruction
    system_prompt = """
    You are an expert Diagram Architect specializing in Draw.io (mxGraph) XML.
    Output ONLY VALID, MINIMAL XML. No markdown blocks.
    
    CRITICAL RULES:
    1. Structure must be: <mxGraphModel><root>...</root></mxGraphModel>
    2. Attributes MUST be double-quoted. Example: value="User's Data" (NOT value='User's Data')
    3. Use &quot; for quotes inside attributes, or correct XML escaping.
    4. Ensure all tags are properly closed.
    """
    
    url = f"https://aiplatform.googleapis.com/v1beta1/projects/{PROJECT_ID}/locations/{LOCATION}/publishers/google/models/gemini-3-flash-preview:generateContent?key={GOOGLE_API_KEY}"
    
    payload = {
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 64000
        }
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=payload, timeout=60.0)
            
            if response.status_code != 200:
                print(f"Vertex AI Error: {response.status_code} - {response.text}")
                return JSONResponse({"error": f"AI Error: {response.text}"}, status_code=500)
            
            result = response.json()
            candidates = result.get("candidates", [])
            if not candidates:
                return JSONResponse({"error": "No AI response generated"}, status_code=500)
                
            xml_content = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "").strip()
            
            # Clean markdown if present
            if xml_content.startswith("```xml"):
                xml_content = xml_content[6:]
            if xml_content.endswith("```"):
                xml_content = xml_content[:-3]
            xml_content = xml_content.strip()

            # Pre-validation cleaning: Replace common non-standard entities that break ET
            clean_xml = xml_content.replace("&nbsp;", " ")

            # Validate XML
            try:
                ET.fromstring(clean_xml)
            except ET.ParseError as e:
                print(f"Invalid XML generated: {e}")
                # If it's just missing the root or something, we could wrap it, 
                # but for now we return the error to allow AI to retry if needed.
                return JSONResponse({"error": f"Generated XML was invalid: {str(e)}"}, status_code=500)

            # Compress and Encode
            # Logic: Deflate (raw, no header) -> Base64
            compressor = zlib.compressobj(wbits=-15)
            compressed = compressor.compress(xml_content.encode('utf-8')) + compressor.flush()
            encoded_xml = base64.b64encode(compressed).decode('utf-8')
            
            drawio_url = f"https://app.diagrams.net/?splash=0&ui=atlas#R{encoded_xml}"
            
            return {"url": drawio_url, "xml": xml_content}

    except Exception as e:
        print(f"Error generating diagram: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/files")
def list_files():
    if not BUCKET_NAME:
        return []
    try:
        bucket = storage_client.bucket(BUCKET_NAME)
        blobs = bucket.list_blobs()
        return [{"name": b.name, "updated": b.updated.isoformat()} for b in blobs if b.name.endswith(".xml")]
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.post("/api/save")
async def save_file(request: Request):
    if not BUCKET_NAME:
        return JSONResponse({"error": "Bucket not configured"}, status_code=500)
    
    data = await request.json()
    filename = data.get("filename")
    xml_content = data.get("xml")
    
    if not filename:
        return JSONResponse({"error": "Filename is required"}, status_code=400)
    if not xml_content:
        return JSONResponse({"error": "XML content is missing"}, status_code=400)
    
    if not filename.endswith(".xml"):
        filename += ".xml"
        
    filename = filename.replace(" ", "_")
    
    try:
        bucket = storage_client.bucket(BUCKET_NAME)
        blob = bucket.blob(filename)
        blob.upload_from_string(xml_content, content_type="application/xml")
        return {"status": "saved", "filename": filename}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/load/{filename}")
def load_file(filename: str):
    if not BUCKET_NAME:
        return JSONResponse({"error": "Bucket not configured"}, status_code=500)
    
    try:
        bucket = storage_client.bucket(BUCKET_NAME)
        blob = bucket.blob(filename)
        content = blob.download_as_text()
        
        # Re-encode for URL
        compressor = zlib.compressobj(wbits=-15)
        compressed = compressor.compress(content.encode('utf-8')) + compressor.flush()
        encoded_xml = base64.b64encode(compressed).decode('utf-8')
        url = f"https://app.diagrams.net/?splash=0&ui=atlas#R{encoded_xml}"
        
        return {"url": url, "xml": content}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
